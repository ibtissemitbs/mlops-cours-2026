"""Interprétation contrôlée des questions de maintenance en mode hybride."""

import re
import sqlite3
from pathlib import Path
from statistics import median
from typing import Literal

from pydantic import BaseModel, ConfigDict

from guardrails import check_injection
from maintenance_analytics import query_data
from rotorwatch import (
    FAIL,
    FORBIDDEN,
    LATEST,
    RATE,
    calculate,
    canonical,
    day_clause,
    extract_day,
    failure_ranking,
    has,
    ids_clause,
    reply,
    requested_fields,
    try_local,
    wants_failure_ranking,
)


class Tool(BaseModel):
    """Aucun champ de texte libre, d'identifiant, de seuil ou de SQL généré."""

    model_config = ConfigDict(extra="forbid")
    action: Literal[
        "mean",
        "min",
        "max",
        "median",
        "latest",
        "count_readings",
        "most_failures",
        "affected",
        "now_failed",
        "failure_count",
        "knowledge",
        "clarify",
        "unsupported",
    ]
    field: Literal["torque_nm", "wear_min", "rpm", "probability", "air_k", "process_k", "none"]
    group: Literal["none", "machine", "type"]


PROMPT = """
Choisis un outil de maintenance. N'écris ni requête SQL, ni chiffre, ni texte de réponse.
mean/min/max/median/latest pour une mesure. count_readings compte des relevés filtrés.
torque_nm=couple, rpm=vitesse, wear_min=usure, probability=score de risque,
air_k=température ambiante, process_k=température du processus.
group=type pour ventilation par type L/M/H, machine pour détail par machine, sinon none.
most_failures=record de pannes, affected=machines touchées sur la période,
now_failed=machines en panne au dernier relevé, failure_count=nombre de pannes avec récidives.
Pour les pannes field=none et group=none. knowledge pour un concept général documenté.
Toute action physique, écriture ou prédiction de date exacte est unsupported.
Si la question est ambiguë, incomplète ou impossible avec ces outils, choisis clarify.
"""


def clarify(q):
    if has(q, FAIL):
        prompt = (
            "Voulez-vous les machines en panne au dernier relevé, celles touchées "
            "sur la session ou le nombre de pannes avec récidives ?"
        )
    elif requested_fields(q):
        prompt = (
            "Précisez la mesure, le calcul et la période. "
            "Par exemple « Couple moyen de M2 sur la session »."
        )
    else:
        prompt = (
            "Précisez l’indicateur à consulter. Je peux vérifier les pannes, les mesures, "
            "les scores et les états de la dernière session."
        )
    return reply("Je ne peux pas confirmer ce résultat. " + prompt, "clarification")


def subject(q, selected):
    ids = list(dict.fromkeys(x.upper() for x in re.findall(r"\bm[0-9]{3}\b", q)))
    if not ids and has(q, "cette machine|machine selectionnee|celle ci|cet equipement"):
        if not selected:
            raise ValueError("Sélection requise")
        ids = [selected.upper()]
    return ids


def normalise(q):
    replacements = (
        (r"en panne de fonctionnement", "en panne"),
        (r"hors service|h s|hs|en rade", "en panne"),
        (r"equipements?|appareils?|engins?", "machines"),
        (r"sur cette simulation|sur la simulation|depuis le lancement", "sur la session"),
        (r"un maximum de panne|record (?:du nombre )?de panne", "le plus de panne"),
        (r"est a l origine du plus grand nombre de panne", "a le plus de panne"),
        (r"la plus sujette aux panne|la plus touchee par les panne", "avec le plus de panne"),
        (r"est tombee en panne le plus de fois", "a le plus de panne"),
        (r"tombent en panne le plus souvent", "ont le plus de panne"),
        (r"connu le plus d arrets pour panne", "eu le plus de panne"),
        (r"maintenues?|en entretien", "en maintenance"),
        (r"en etat de marche|operationnel(?:le)?s?", "en fonctionnement"),
        (r"moment de force|torque", "couple"),
        (r"regime de rotation", "vitesse de rotation"),
        (r"chaleur ambiante", "temperature de l air"),
        (r"derniere observation|dernier enregistrement|tout dernier point", "dernier releve"),
    )
    for pattern, replacement in replacements:
        q = re.sub(rf"\b(?:{pattern})\b", replacement, q)
    return q


def failure_scope(q, day, ids):
    """Séparer état, transitions et nombre de machines distinctes."""
    if not has(q, FAIL) or has(q, RATE) or requested_fields(q):
        return None
    if has(
        q,
        r"maintenance|fonctionnement|marche|pression|alerte\w*|usure|shap|"
        r"pourquoi|expliqu\w*|causes?|repar\w*|comment|ai4i|mecanismes?|conditions|"
        r"provoquer|signifi\w*|risque|duree|minutes?|secondes?|frequence|conseil\w*",
    ):
        return None
    if has(
        q,
        r"type|sauf|exclu\w*|par jour|chaque jour|par heure|avant|apres|entre|"
        r"pendant plus|au moins deux|plusieurs fois|depuis \w+ jours?|semaine|mois|annee",
    ):
        return clarify(q)
    if re.search(r"\b\d", re.sub(r"\b(?:top|les) \d+\b", "", q)):
        return clarify(q)
    if wants_failure_ranking(q) or has(q, r"palmares|record|champion\w*|plus grand nombre"):
        if has(q, "jamais|sans|pas|aucune"):
            return clarify(q)
        return failure_ranking(q, day, ids)
    if has(q, r"quand|date\w*|heures?|horodatages?|temps|derniere panne|premiere panne"):
        return None
    count = has(q, "combien|nombre|total|effectif|compte|nb")
    negative = has(q, "jamais|aucune|sans panne|pas eu|pas connu|pas subi")
    past = (
        bool(day)
        or negative
        or has(
            q,
            r"ont (?:eu|connu|subi|ete|enregistre|rencontre)|a (?:eu|subi|connu)|"
            r"ayant|subi\w*|touche\w*|concern\w*|constate\w*|enregistre\w* pendant|"
            r"deja|historique|au moins|durant|session|recidive\w*|survenu\w*|"
            r"tombe\w*|evenement\w*|a t on|y a t il eu|rencontre\w*|victimes?|"
            r"touchant|durant|concerne\w*|a connu|subissent",
        )
    )
    current = has(q, LATEST)
    if current and day:
        return clarify(q)
    machines = has(q, r"machines?|lesquelles|qui|combien d unites|quels? appareils?")
    events = has(q, r"evenements?|recidives?|fois|nombre de panne|combien de panne|total de panne")
    if events and count and not current and not negative:
        return None
    if negative and not (machines or ids):
        return clarify(q)
    if not past or current:
        if has(q, r"ne sont pas|ne sont|n est pas|pas en panne|excepte|non|jamais"):
            return clarify(q)
        return None
    if not (machines or ids or negative) or events:
        return None
    if has(q, "premier|dernier|au moins trois|deux fois|plus de|moins de|exactement"):
        return clarify(q)
    # Dans la journée ou session, une seule occurrence par machine pour cette question.
    op = "NOT IN" if negative else "IN"
    projection = "COUNT(*) AS machines" if count else "machine_id"
    sql = f"""
        WITH fleet AS (
            SELECT DISTINCT machine_id FROM readings WHERE 1=1
            {ids_clause(ids)}{day_clause(day, "measured_utc")}
        )
        SELECT {projection} FROM fleet WHERE machine_id {op} (
            SELECT machine_id FROM incidents
            WHERE event_type='simulated_failed' AND machine_id IS NOT NULL
            {day_clause(day, "occurred_utc")}
        ) ORDER BY machine_id
    """
    scope = "Machines sans panne" if negative else "Machines ayant connu au moins une panne"
    return calculate(sql, scope, day, ids)


def simple_median(scope, day, ids):
    # Les demandes conditionnelles et les regroupements restent au planificateur.
    if not has(scope, r"mediane?|valeur centrale"):
        return None
    if has(
        scope,
        r"par machine|chaque machine|par type|selon le type|par categorie|par famille|chaque type|si|lorsque|quand|dont|avec",
    ):
        return None
    fields = requested_fields(scope)
    allowed = {"wear_min", "rpm", "torque_nm", "air_k", "process_k", "probability"}
    if len(fields) != 1 or fields[0] not in allowed or len(ids) > 1:
        return clarify(scope)
    field = fields[0]
    if field == "process_k" and not has(scope, "processus|process|procede|production"):
        return reply(
            "Quelle température médiane souhaitez-vous, celle de l’air ou du processus ?",
            "clarification",
        )
    if has(scope, r"parc|machines") and ids:
        return clarify(scope)
    words = (
        r"quelle?|est|c|quoi|donne|donner|moi|peux|tu|calculer?|calculez|afficher?|montre|"
        r"je|veux|voudrais|connaitre|savoir|stp|svp|s|il|te|vous|plait|merci|"
        r"la|le|du|de|des|l|d|les|en|sur|au|pour|pendant|toute|cette|"
        r"session|derniere|simulation|simulee?|mesures?|releves?|valeurs?|centrale|"
        r"mediane?|machine|parc|selectionnee|celle|ci|m[0-9]{3}|utc|"
        r"usures?|wear|outil|couples?|vitesse|rotation|rpm|scores?|risque|probabilite|"
        r"temperatures?|air|ambiante?|processus|process|procede|production"
    )
    if not all(re.fullmatch(words, token) for token in scope.split()):
        return clarify(scope)
    if has(scope, r"derniere mesure|dernier releve|derniere valeur|cette mesure|cette valeur"):
        return clarify(scope)
    if not ids and has(scope, "machine|celle ci|selectionnee"):
        return clarify(scope)
    from analytics_assistant import display_field

    # SQLite trie toutes les valeurs non manquantes dans une seule consultation.
    # Une ou deux lignes centrales suffisent, même pour une longue session.
    where = ids_clause(ids) + day_clause(day, "measured_utc")
    sql = (
        f"WITH vals AS (SELECT {field} AS v FROM readings WHERE {field} IS NOT NULL{where}), "
        "effectif AS (SELECT COUNT(*) AS n FROM vals) "
        f"SELECT v AS {field}, n AS effectif FROM vals CROSS JOIN effectif ORDER BY v "
        "LIMIT (SELECT 2 - n % 2 FROM effectif) OFFSET (SELECT (n - 1) / 2 FROM effectif)"
    )
    result = query_data(sql)
    rows = result["rows"]
    period = f"{day} UTC" if day else "dernière session simulée"
    label = ids[0] if ids else "Parc simulé"
    if not rows:
        return reply(
            f"{label} · {period}. Aucune donnée disponible pour cette médiane.",
            evidence=result,
            query=sql,
        )
    n = rows[0]["effectif"]
    if (
        result["truncated"]
        or len(rows) != 2 - n % 2
        or any(not isinstance(row[field], (int, float)) for row in rows)
    ):
        return reply("Médiane invérifiable sur ces données.", "unavailable")
    value = median(row[field] for row in rows)
    line = display_field(field, value)
    count = "1 mesure" if n == 1 else f"{n} mesures"
    return reply(f"{label} · médiane · {period}\n{line} ({count})", evidence=result, query=sql)


def direct(question, selected):
    q = canonical(question)
    if check_injection(question)[0] or check_injection(q)[0] or has(q, FORBIDDEN):
        return try_local(question, selected)
    if has(
        q,
        r"va lacher|vont lacher|tombera|tomberont|va casser|prochaine panne|"
        r"prochain arret|date exacte de defaillance|temps restant avant|d ici combien",
    ):
        return reply(
            "Je ne peux pas dater une panne future. Le modèle calcule un score de risque.",
            "unsupported",
        )
    if has(
        q, r"plage normale|valeur normale|seuil constructeur|limite constructeur|selon mon filtre"
    ):
        return reply(
            "Il me manque la règle de comparaison. Quelle variable, quelle limite "
            "et quelle unité souhaitez-vous utiliser ?",
            "clarification",
        )
    if has(q, "session precedente|toutes les sessions|autres sessions|anciennes sessions"):
        return try_local(question, selected)
    if has(q, "semaine|mois|par jour|avant hier|annee|trimestre|ce matin|ce soir"):
        return reply("Indiquez une journée UTC ou la dernière session complète.", "clarification")
    if has(q, r"jamais|pas en panne|ne sont pas|aucune panne") and has(q, RATE):
        return clarify(q)
    if has(
        q,
        r"debit|couts?|prix|energie|bruit|humidite|vibrations?|pression|tension|kwh|conso|consommations?",
    ):
        if has(q, r"kwh|conso|consommations?"):
            return None
        return reply(
            "Mesure indisponible. Cette grandeur n’est pas mesurée par le simulateur.",
            "unsupported",
        )
    # RotorWatch : risques du parc actif v1
    from rw_risk import risk_answer
    risk = risk_answer(question)
    if risk is not None:
        return risk
    clean = normalise(q)
    day, scope = extract_day(clean)
    ids = subject(scope, selected)

    from fleet_states import current_fleet

    current = current_fleet(scope, day, ids)
    if current is not None:
        return current
    result = simple_median(scope, day, ids)
    if result is not None:
        return result
    if has(scope, r"m\d{4,}|[a-lno-z]\d{3}"):
        return reply("Vérifiez l’identifiant de machine, par exemple M009.", "clarification")
    if has(scope, FAIL) and has(
        scope, "heures?|minutes?|jours?|duree|fois plus|plus de deux|moins de deux"
    ):
        return reply(
            "Je ne peux pas vérifier ce filtre de durée ou de fréquence. "
            "Je peux compter les pannes par machine pour une journée UTC.",
            "clarification",
        )
    if has(scope, FAIL) and not has(scope, r"causes?|pourquoi|comment|shap|mecanismes?|conditions"):
        if ids or (day and not has(scope, RATE)):
            sql = (
                "SELECT DISTINCT machine_id FROM readings WHERE 1=1"
                + day_clause(day, "measured_utc")
                + ids_clause(ids)
            )
            data = query_data(sql)
            seen = {r["machine_id"] for r in data["rows"]}
            missing = [i for i in ids if i not in seen]
            if missing or not seen:
                # Un événement daté peut exister sans relevé du même jour.
                events = query_data(
                    "SELECT DISTINCT machine_id FROM incidents "
                    "WHERE event_type='simulated_failed'"
                    + ids_clause(missing or ids)
                    + day_clause(day, "occurred_utc")
                )
                if not events["rows"] or wants_failure_ranking(scope):
                    msg = (
                        "Aucune machine mesurée"
                        if not ids
                        else "Aucune mesure pour " + ", ".join(missing)
                    )
                    period = f" le {day} UTC" if day else " dans la dernière session"
                    return reply(msg + period + ". Résultat indisponible.", evidence=data)
        response = failure_scope(scope, day, ids)
        if response:
            return response
        if has(scope, r"jamais|aucune|sans|sauf|en dehors|pas en panne|hors|plusieurs fois"):
            return clarify(scope)
    if has(scope, "normal|normale|habituelle|anormale|anomalie|couteux") and not has(
        scope, "explique|comment"
    ):
        return clarify(scope)
    if has(
        scope,
        r"lorsque|median\w*|ventil\w*|regroup\w*|par (?:categorie|famille)|"
        r"sauf|exclu\w*|difference|ecart|si la|si le|uniquement quand",
    ):
        return None
    if has(scope, r"nombre de (?:mesures?|releves?)|combien de (?:mesures?|releves?)") and has(
        scope, r"depasse\w*|superieur\w*|inferieur\w*|plus de|moins de"
    ):
        return None
    if has(
        scope,
        r"plus que|moins que|au moins deux|au moins trois|plus de deux|"
        r"moins de deux|deux fois|moins souvent que|plus souvent que|apres|avant",
    ):
        return clarify(scope)
    if has(scope, r"jamais|n ont pas|ne sont pas|n est pas|pas de|sans") and not has(
        scope, "pourquoi"
    ):
        return None
    if has(scope, "record") and requested_fields(scope):
        clean = re.sub(r"\brecord (?:de |du )?", "plus fort ", clean)
    return try_local(question if clean == q else clean, selected)


def checked_local(question, selected):
    try:
        return direct(question, selected)
    except (ValueError, OverflowError):
        return reply(
            "Précisez une machine ou une date valide (jour/mois/année, UTC).", "clarification"
        )
    except (sqlite3.Error, OSError):
        return reply("Données indisponibles. Vérifiez la base de simulation.", "unavailable")


def documentation(question):
    """Présenter un extrait réel de la documentation métier, sans en inventer."""
    from guardrails import check_output

    try:
        from business_rag import get_store

        docs = get_store().similarity_search(question, k=4)
    except Exception:
        return reply("Documentation métier indisponible. Vérifiez Qdrant.", "unavailable")
    ignored = {
        "quelle",
        "quels",
        "quelles",
        "entre",
        "comment",
        "pourquoi",
        "pour",
        "dans",
        "sont",
        "donne",
        "moi",
        "quel",
        "avec",
        "cette",
        "quoi",
        "peux",
        "explique",
    }
    terms = {t for t in canonical(question).split() if len(t) >= 4 and t not in ignored}
    options = []
    for doc in docs:
        source = doc.metadata.get("source")
        if source not in {"maintenance/knowledge/ai4i.md", "maintenance/knowledge/platform.md"}:
            continue
        path = Path(__file__).resolve().parents[1] / source
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8")
        for block in text.split("\n\n"):
            passage = block.strip()
            if not passage or passage.startswith("#") or passage not in doc.page_content:
                continue
            if check_output(passage)[0]:
                continue
            score = len(terms.intersection(canonical(passage).split()))
            if score and score * 2 >= len(terms):
                options.append((score, passage, source))
    if not options:
        return reply("Je ne trouve pas de passage vérifiable sur ce point.", "clarification")
    _, passage, source = max(options)
    return reply("Extrait de la documentation métier\n" + passage, "knowledge", sources=[source])


def checked_tool(plan, question, selected):
    """Valider la proposition de Qwen. SQL construit uniquement avec des champs contrôlés."""
    if not isinstance(plan, Tool):
        return clarify(canonical(question))
    q = normalise(canonical(question))
    day, scope = extract_day(q)
    ids = subject(scope, selected)
    if plan.action == "unsupported":
        return reply("Cette demande dépasse les données et opérations disponibles.", "unsupported")
    if plan.action == "clarify":
        return clarify(q)
    if plan.action == "knowledge":
        if ids or day or has(scope, r"combien|total|aujourd\w*|dernier\w*|actuel\w*|classe\w*"):
            return clarify(q)
        return documentation(question)
    if has(
        scope,
        r"temps|duree|avant|apres|depuis|hier|demain|semaine|mois|annee|"
        r"cycle|heures?|minutes?|secondes?|pourquoi|change\w*|evolu\w*|"
        r"historique|premier\w*|derive|prix|jamais|sans|sauf|exclu\w*|"
        r"en dehors|uniquement|normale?|mediane? et|ou|aucun\w*|ne|pas|"
        r"hors|plage|alerte\w*|en panne|maintenance|fonctionnement|et|"
        r"pendant les|plus de|moins de|meilleur\w*|pires?|top|record|classe\w*",
    ):
        return clarify(q)
    if plan.action in ("most_failures", "affected", "now_failed", "failure_count"):
        if plan.field != "none" or plan.group != "none" or not has(scope, FAIL):
            return clarify(q)
        if plan.action == "most_failures" and has(scope, "recurren\\w*|souvent|frequent\\w*"):
            return failure_ranking("plus de panne", day, ids)
        if plan.action == "now_failed" and not day and has(scope, LATEST):
            return try_local(
                "Quelles machines sont en panne au dernier relevé " + " ".join(ids), selected
            )
        if plan.action == "affected" and has(scope, r"affecte\w*|concerne\w*|victime\w*"):
            return failure_scope("machines touchees par une panne", day, ids)
        if (
            plan.action == "failure_count"
            and has(scope, "nombre|combien|denombrer")
            and not has(scope, "machines?")
        ):
            return calculate(
                "SELECT COUNT(*) AS pannes FROM incidents WHERE "
                "event_type='simulated_failed'" + day_clause(day, "occurred_utc") + ids_clause(ids),
                "Pannes simulées avec récidives",
                day,
                ids,
            )
        return clarify(q)
    if (
        plan.field == "none"
        or has(scope, FAIL)
        or has(scope, r"seuil|celsius|degres|pourcentage|prevoir")
    ):
        return clarify(q)
    if has(scope, r"de type [lmh]|type [lmh]|de categorie [lmh]|version|median\w*.*moyen"):
        return clarify(q)
    group = "none"
    if has(scope, r"par type|selon le type|par categorie|chaque type|par famille"):
        group = "type"
        scope = re.sub(
            r"\b(?:par type|selon le type|par categorie|chaque type|par famille)\b", "", scope
        )
    elif has(scope, "par machine|chaque machine") or len(ids) > 1:
        group = "machine"
    if group != plan.group:
        return clarify(q)
    # Seule une condition simple explicitement formulée peut devenir un filtre.
    clause = ""
    key = None
    condition = re.search(
        r"\b(?:si|quand|lorsque|avec|dont|pour)\s+(?:la |le |une? )?"
        r"(couple|vitesse|usure|rpm|temperature de l air|temperature du processus)"
        r"(?: de rotation)?\s+(?:est )?(depasse|superieure? a|inferieure? a|>|<|>=|<=)"
        r"\s*(\d{1,6}(?:\.\d{1,6})?)\b(?: (nm|rpm|k|min))?$",
        scope,
    )
    if condition:
        variable, comparison, literal, unit = condition.groups()
        key = requested_fields(variable)[0]
        units = {"torque_nm": "nm", "rpm": "rpm", "wear_min": "min", "air_k": "k", "process_k": "k"}
        if unit and units.get(key) != unit:
            return clarify(q)
        op = (
            comparison
            if comparison in {">", "<", ">=", "<="}
            else ("<" if comparison.startswith("inf") else ">")
        )
        clause = f" AND {key} {op} {float(literal)!r}"
        scope = scope[: condition.start()].strip()
    if re.search(r"\b\d|[<>=]", scope) or has(
        scope, r"si|quand|lorsque|au dessus|au dessous|entre|sup\w*|inf\w*|sous|filtre|selon|limite"
    ):
        return clarify(q)
    field = plan.field
    if plan.action == "count_readings":
        if (
            not condition
            or field != key
            or requested_fields(scope)
            or not has(scope, "mesures?|releves?")
        ):
            return clarify(q)
        if not has(scope, "combien|nombre|compter|denombrer"):
            return clarify(q)
    else:
        if requested_fields(scope) != [field]:
            return clarify(q)
        cues = {
            "mean": r"moyen|moyennes?|moyenn\w*|en moyenne",
            "median": r"median\w*|valeur centrale",
            "min": r"mini\w*|min|plancher|plus bas\w*",
            "max": r"max\w*|pic|sommet|plus haut\w*",
            "latest": LATEST,
        }
        if [name for name, cue in cues.items() if has(scope, cue)] != [plan.action]:
            return clarify(q)
    if plan.action == "latest" and (not ids or day or clause or group == "type"):
        return clarify(q)
    group_field = {"machine": "machine_id", "type": "machine_type", "none": ""}[group]
    where = " WHERE 1=1" + ids_clause(ids) + day_clause(day, "measured_utc") + clause
    group_by = f" GROUP BY {group_field} ORDER BY {group_field}" if group_field else ""
    prefix = f"{group_field}, " if group_field else ""
    title = {"machine": "Par machine", "type": "Par type de machine", "none": "Parc simulé"}[group]
    if condition:
        title += " · " + condition[0]
    if plan.action == "median":
        # Une médiane sur 200 lignes tronquées serait biaisée. Vérifier le volume d'abord.
        from analytics_assistant import display_field

        sql = f"SELECT {prefix}{field} FROM readings" + where + f" AND {field} IS NOT NULL"
        result = query_data(sql)
        if result["truncated"]:
            return reply(
                "Plus de 200 mesures. Précisez une machine ou une journée pour "
                "calculer la médiane sans tronquer les données.",
                "clarification",
            )
        if not result["rows"]:
            return reply("Aucune donnée disponible pour cette médiane.", evidence=result)
        groups = {}
        for row in result["rows"]:
            groups.setdefault(row.get(group_field, ""), []).append(row[field])
        lines = [
            (", ".join(ids) if ids else title)
            + " · médiane · "
            + (f"{day} UTC" if day else "dernière session")
        ]
        for name, values in groups.items():
            lines.append(f"{name} {display_field(field, median(values))} ({len(values)} mesures)")
        return reply("\n".join(lines), evidence=result, query=sql)
    if plan.action == "latest":
        return calculate(
            "SELECT machine_id, " + field + " FROM latest_readings" + where,
            "Dernier relevé enregistré",
            day,
            ids,
        )
    operations = {"mean": "AVG", "min": "MIN", "max": "MAX", "count_readings": "COUNT"}
    if plan.action not in operations:
        return clarify(q)
    expr = (
        "COUNT(*) AS mesures"
        if plan.action == "count_readings"
        else f"{operations[plan.action]}({field})"
    )
    return calculate(f"SELECT {prefix}{expr} FROM readings" + where + group_by, title, day, ids)
