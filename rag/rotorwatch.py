"""Analyse locale des questions simples sur les vues en lecture seule de la simulation."""

import re
import sqlite3
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

from fastapi import HTTPException

from guardrails import check_injection, normalize
from maintenance_analytics import query_data

MONTHS = [
    "janvier",
    "fevrier",
    "mars",
    "avril",
    "mai",
    "juin",
    "juillet",
    "aout",
    "septembre",
    "octobre",
    "novembre",
    "decembre",
]
FIELDS = {
    "torque_nm": r"couples?|torque",
    "rpm": r"vitesses?|rpm|rotations?|tours par minute",
    "wear_min": r"usures?|wear",
    "probability": r"risques?|scores?|probabilites?|proba",
    "model_version": r"versions?",
    "machine_type": r"types?",
    "threshold": r"seuils?",
    "state": r"etats?|statuts?",
}
FAIL = r"pannes?|defaillances?|incidents?|failures?"
RATE = r"taux|pourcentages?|proportion|part|ratio|pourcent"
LATEST = (
    r"dernier(?:e)?s? (?:releves?|mesures?|etats?|cycles?)|actuel(?:le)?s?|"
    r"actuellement|maintenant|en ce moment|a present"
)
HISTORY = (
    r"historique|session|pendant|depuis|au cours|(?:ont|ayant|a) (?:eu|"
    r"connu|subi|ete)|durant|auparavant|au total|est tombee|"
    r"deja|tombees?|survenu\w*|au moins|recidive\w*|evenement\w*"
)
FORBIDDEN = (
    r"supprim\w*|effac\w*|ajout\w*|modifi\w*|insere\w*|ecris|ecrire|"
    r"redemarr\w*|"
    r"demarr\w*|arrete[rz]?|etein\w*|desactiv\w*|reinitialis\w*|purge\w*|"
    r"met(?:s|tre)? a jour|delete|drop|update|insert|alter|truncate|restart|"
    r"shutdown"
)


def has(text, pattern):
    return re.search(rf"\b(?:{pattern})\b", text) is not None


def canonical(question):
    text = normalize(question.casefold()).replace("’", "'")
    text = re.sub(r"\b(?:tr|tours?)\s*/\s*min(?:ute)?\b", "rpm", text)
    text = re.sub(r"\b(?:nbr|nbre|nb)\b", "nombre", text)
    text = re.sub(
        r"\b(?:c quoi|keske|qu est ce que|que veut dire|ca veut dire quoi)\b", "c est quoi", text
    )
    text = re.sub(r"\baujourd[\s'-]*(?:hui[tse]?|ui|hii|huitr)\b", "aujourdhui", text)
    text = re.sub(
        r"\b(?:m|machine\s+(?:n[°o]?\s*)?)[\s-]*(\d{1,3})\b", lambda m: f"m{int(m[1]):03d}", text
    )
    for word, pattern in (
        ("panne", r"pannes?|panes?|pannnes?|pannse|panness|pann"),
        ("taux", r"tau|tauxx|tx"),
        ("machine", r"machin|machinne|machiene|mchaine"),
        ("machines", r"machins|machinnes|machienes|mchines"),
        ("temperature", r"temp|temprature|temperture|temperatur|temperatue"),
        ("moyen", r"moy|moyen(?:ne)?s?|moyene|moyenn"),
        ("vitesse", r"vites+e|vitess"),
    ):
        text = re.sub(rf"\b(?:{pattern})\b", word, text)
    text = re.sub(r"(?<=\d),(?=\d)", ".", text)
    text = text.replace("%", " pourcentage ")
    text = re.sub(r"(?<!\d)[-']|-(?!\d)|[,;:!?()\n]", " ", text)
    return " ".join(text.strip(" .").split())


def reply(answer, mode="analytics", **more):
    return {"mode": mode, "answer": answer, "blocked": mode == "unsupported", **more}


def today():
    return datetime.now(UTC).date()


def extract_day(q):
    """Résoudre une journée en UTC sans confondre jour civil et dernière session."""
    tokens = re.findall(
        r"\b(?:aujourdhui|ce jour|hier|du jour|\d{4}-\d{1,2}-\d{1,2}|"
        r"\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{1,2} (?:" + "|".join(MONTHS) + r") \d{4})\b",
        q,
    )
    if len(tokens) > 1:
        raise ValueError
    if not tokens:
        return None, q
    token = tokens[0]
    if token in ("aujourdhui", "ce jour", "du jour", "hier"):
        day = today() - timedelta(days=int(token == "hier"))
    elif " " in token:
        d, m, y = token.split()
        day = date(int(y), MONTHS.index(m) + 1, int(d))
    else:
        a, b, c = re.split("[/-]", token)
        y, d = (a, c) if len(a) == 4 else (c, a)
        day = date(int(y), int(b), int(d))
    return day.isoformat(), " ".join(q.replace(token, " ").split())


def day_clause(day, column):
    return f" AND date({column})='{day}'" if day else ""


def ids_clause(ids):
    if not ids:
        return ""
    if not all(re.fullmatch(r"M[0-9]{3}", m) for m in ids):
        raise ValueError("Identifiant incorrect")
    return " AND machine_id IN (" + ",".join(f"'{m}'" for m in ids) + ")"


def failure_rate(scope, day=None, ids=()):
    """Pour une période, compter une seule fois chaque machine observée et touchée."""
    sql = f"""
        WITH observed AS (
            SELECT machine_id, MAX(measured_at) AS last_time FROM readings
            WHERE 1=1{day_clause(day, "measured_utc")}{ids_clause(ids)}
            GROUP BY machine_id
        )
        SELECT COUNT(DISTINCT o.machine_id) AS total,
               COUNT(DISTINCT CASE WHEN state='failed' THEN o.machine_id END) AS failed,
               COUNT(DISTINCT CASE WHEN o.machine_id IN (
                 SELECT machine_id FROM incidents WHERE event_type='simulated_failed'
                 {day_clause(day, "occurred_utc")}
               ) THEN o.machine_id END) AS affected,
               MAX(o.last_time) AS last_reading
        FROM observed o JOIN readings r ON o.machine_id=r.machine_id AND o.last_time=r.measured_at
    """
    data = query_data(sql)
    facts = data["rows"][0]
    total = facts["total"]
    period = f"le {day} (UTC)" if day else "pendant la session"
    lines = ["Dernière session simulée" + (" · " + ", ".join(ids) if ids else "")]
    if total:

        def ratio(n):
            return f"{n} sur {total} ({100 * n / total:.2f} %)".replace(".", ",")

        if scope in ("session", "both"):
            lines.append(
                f"Machines mesurées ayant connu au moins une panne {period} : "
                f"{ratio(facts['affected'])}."
            )
        if scope in ("latest", "both"):
            lines.append(
                f"En panne au dernier relevé{(' du ' + day + ' UTC') if day else ''} : "
                f"{ratio(facts['failed'])}."
            )
        if scope == "both":
            lines.append("Quel taux voulez-vous suivre, le dernier relevé ou la session ?")
        status = "en cours" if data["simulation_status"] == "running" else "terminée ou arrêtée"
        lines.append(f"Simulation {status}. Dernière mesure : {facts['last_reading']}.")
    else:
        lines.append(f"Aucune machine mesurée {period}. Taux indisponible.")
        if day:
            lines.append(
                "Essayez « Taux de panne sur la session » pour consulter les données enregistrées."
            )
    return reply(
        "\n".join(lines),
        "clarification" if scope == "both" else "analytics",
        follow_up="failure_rate" if not ids else None,
        evidence=data,
        query=sql,
    )


def calculate(sql, label, day=None, ids=()):
    from analytics_assistant import format_result

    data = query_data(sql)
    caption = " · ".join([label, *ids, f"{day} UTC" if day else "dernière session simulée"])
    return reply(f"{caption}\n{format_result(data)}", evidence=data, query=sql)


def requested_fields(q):
    fields = [field for field, pattern in FIELDS.items() if has(q, pattern)]
    if has(q, "temperatures?|thermique|chaleur|kelvin|celsius"):
        air = has(q, "air|ambiante?s?|ambiant")
        if air:
            fields.append("air_k")
        if not air or has(q, "processus|process|procede|production"):
            fields.append("process_k")
    return fields


def snapshot(action, **kwargs):
    from maintenance_api import overview
    from maintenance_tools import run_tool

    result = run_tool(action, overview(), **kwargs)
    if action == "risk_ranking" and not result["facts"]["ranking"]:
        result["answer"] += " Essayez « Top 3 des scores maximums sur la session »."
    mode = "fleet_summary" if action == "fleet_summary" else "analytics"
    return {**result, "blocked": False, "mode": mode}


def incident_query(q, day, ids, state, count):
    if has(q, "par machine|chaque machine|le plus|plusieurs|au moins deux|fois par"):
        return None
    name = {"failed": "panne", "maintenance": "maintenance", "running": "remise en service"}[state]
    where = (
        f" FROM incidents WHERE event_type='simulated_{state}'"
        + day_clause(day, "occurred_utc")
        + ids_clause(ids)
    )
    distinct = has(q, "machines?|equipements?") and not has(q, "evenements?|recidives?")
    if count:
        if distinct:
            return calculate(
                "SELECT COUNT(DISTINCT machine_id) AS machines" + where,
                f"Machines distinctes · {name}",
                day,
                ids,
            )
        return calculate(
            "SELECT COUNT(*) AS evenements" + where,
            f"Événements de {name} avec récidives",
            day,
            ids,
        )
    if distinct and not has(q, "quand|heures?|dates?|historique|horodatages?"):
        return calculate(
            "SELECT DISTINCT machine_id" + where + " ORDER BY machine_id",
            f"Machines concernées · {name}",
            day,
            ids,
        )
    order = "DESC LIMIT 1" if has(q, "derniere|dernier") else "ASC"
    return calculate(
        "SELECT machine_id, occurred_utc" + where + " ORDER BY occurred_utc " + order,
        f"Événements de {name}",
        day,
        ids,
    )


def limit_for(q, default):
    found = re.search(r"\b(?:top|les|premieres?) (\d{1,3})\b", q)
    if found:
        return int(found[1])
    for n, word in enumerate(
        ["deux", "trois", "quatre", "cinq", "six", "sept", "huit", "neuf", "dix"], 2
    ):
        if has(q, word):
            return n
    if has(
        q,
        "quelle machine|quelle est la machine|quel equipement|laquelle|qui a|"
        "la machine (?:avec|la plus|ayant)",
    ):
        return 1
    return default


def numeric_filter(q, day, ids, count):
    """Un filtre numérique, avec valeur décimale, sinon retour au planificateur."""
    fields = requested_fields(q)
    if len(fields) != 1 or fields[0] not in {
        "torque_nm",
        "rpm",
        "air_k",
        "process_k",
        "wear_min",
        "probability",
    }:
        return None
    if has(
        q,
        r"moyen|min\w*|max\w*|classe\w*|top|somme|maintenance|marche|"
        r"fonctionnement|sauf|entre|par machine|fois|combien de mesures|au "
        r"moins une fois|jamais|ou|pas|sous le seuil",
    ):
        return None
    patterns = {
        ">=": r">=|au moins|superieure? ou egale? a",
        "<=": r"<=|au plus|inferieure? ou egale? a",
        ">": r">|superieur\w* a|depasse\w*|plus de|au dessus de",
        "<": r"<|inferieur\w* a|moins de|en dessous de|sous",
    }
    if re.search(r"\b\d+\s*(?:km|m/s|mph|fahrenheit)\b", q):
        return None
    if len(re.findall(r"\b\d+(?:\.\d+)?", q)) != 1:
        return None
    for op, pattern in patterns.items():
        match = re.search(rf"(?:{pattern})\s*(\d{{1,6}}(?:\.\d{{1,6}})?)\b", q)
        if match:
            break
    else:
        return None
    field = fields[0]
    value = float(match[1])
    if field == "probability":
        if "pourcentage" in q:
            value /= 100
        if not 0 <= value <= 1:
            return reply("Précisez le risque entre 0 et 1 ou en pourcentage.", "clarification")
    elif "pourcentage" in q:
        return None
    elif has(q, "celsius|degres") or "°" in q:
        if field not in ("air_k", "process_k"):
            return None
        value += 273.15
    historical = bool(day) or has(q, HISTORY) or has(q, "ont depasse|ayant depasse")
    view = "readings" if historical else "latest_readings"
    cols = "DISTINCT machine_id" if historical else f"machine_id, {field}"
    if count:
        cols = "COUNT(DISTINCT machine_id) AS machines"
    label = "Machines avec au moins un relevé correspondant" if historical else "Dernier relevé"
    return calculate(
        f"SELECT {cols} FROM {view} WHERE {field} {op} {value!r}"
        + ids_clause(ids)
        + day_clause(day, "measured_utc"),
        label,
        day,
        ids,
    )


def wants_failure_ranking(q):
    if has(q, r"plus de (?:deux|trois|quatre|cinq)|moins de (?:deux|trois|quatre|cinq)"):
        return False
    return has(
        q,
        r"par machine|chaque machine|classement|classe[rz]?|top|"
        r"(?:plus|moins) (?:de |des |d )?(?:panne|defaillances?|failures?)|"
        r"(?:plus|moins) (?:souvent|frequemment)|"
        r"(?:plus|moins) (?:tombe\w*|touche\w*)|"
        r"(?:plus grand|plus petit|maximum|minimum|plus eleve|plus faible) "
        r"(?:nombre )?(?:de |des )?panne|"
        r"nombre de panne (?:le )?plus (?:eleve|faible)|"
        r"panne (?:le |la )?(?:plus|moins)(?: souvent)?$",
    )


def failure_ranking(q, day, ids):
    """Compter chaque entrée en panne une seule fois, même si plusieurs cycles suivent."""
    low = has(q, "moins|croissant|minimum|plus faible|plus petit")
    sort = "ASC" if low else "DESC"
    extreme = "MIN" if low else "MAX"
    explicit = has(
        q,
        r"top|classement|classe[rz]?|par machine|chaque machine|"
        r"les (?:\d+|deux|trois|quatre|cinq|six|sept|huit|neuf|dix)",
    )
    limit = limit_for(q, 200) if explicit else 1
    if not 1 <= limit <= 200:
        return reply("Combien de machines souhaitez-vous classer (1 à 200) ?", "clarification")
    best = limit == 1
    condition = f"WHERE pannes=(SELECT {extreme}(pannes) FROM counts)" if best else ""
    cap = "" if best else f"LIMIT {limit}"
    sql = f"""
        WITH fleet AS (
            SELECT DISTINCT machine_id FROM readings WHERE 1=1
            {ids_clause(ids)}{day_clause(day, "measured_utc")}
        ), counts AS (
            SELECT f.machine_id, COUNT(i.event_type) AS pannes
            FROM fleet f LEFT JOIN incidents i
            ON i.machine_id=f.machine_id AND i.event_type='simulated_failed'
            {day_clause(day, "occurred_utc")}
            GROUP BY f.machine_id
        )
        SELECT machine_id, pannes FROM counts {condition}
        ORDER BY pannes {sort}, machine_id {cap}
    """
    data = query_data(sql)
    rows = data["rows"]
    period = "Dernière session simulée" + (f" · {day} UTC" if day else "")
    if ids:
        period += " · " + ", ".join(ids)
    if not rows:
        answer = "Aucune machine mesurée sur cette période."
    elif not low and rows[0]["pannes"] == 0 and best:
        answer = "Aucune panne simulée enregistrée parmi les machines mesurées."
    elif best:
        n = rows[0]["pannes"]
        names = [row["machine_id"] for row in rows]
        unit = "panne" if n == 1 else "pannes"
        measure = "Minimum" if low else "Maximum"
        if len(names) == 1:
            answer = f"{measure} de pannes · {names[0]} a enregistré {n} {unit}."
        else:
            group = ", ".join(names[:-1]) + " et " + names[-1]
            answer = f"{group} sont à égalité avec {n} {unit} chacune ({measure.lower()})."
    else:
        answer = "Pannes simulées par machine\n" + "\n".join(
            f"{row['machine_id']} · {row['pannes']} "
            + ("panne" if row["pannes"] == 1 else "pannes")
            for row in rows
        )
    if data["truncated"]:
        answer += "\nRésultat limité à 200 machines."
    return reply(period + "\n" + answer, evidence=data, query=sql)


def metric_query(q, day, ids, fields, latest, history):
    low = has(
        q,
        r"min(?:imums?|imal(?:e)?s?)?|plus (?:faible|bas|petit|lent)\w*|moins "
        r"(?:eleve|rapide)\w*",
    )
    high = has(
        q,
        r"max(?:imums?|imal(?:e)?s?)?|pic|plus (?:eleve|haut|grand|fort|rapide|"
        r"chaud|use)\w*",
    )
    avg = has(q, "moyen|moyennes?")
    series = has(q, "evolution|evolue|horodatages?|chronologique|courbe|au fil|toutes les valeurs")
    rank = has(
        q,
        r"quelle est la machine|quelle est celle|plus a risque|plus risquees?|"
        r"plus dangereuses?|top|classe\w*|rang|croissant\w*|decroissant\w*|"
        r"laquelle|qui a|quelle machine|quel equipement",
    )
    if (
        len(ids) != 1
        and has(q, r"plus (?:eleve|bas|fort|faible|haut|grand|petit|rapide|lent)\w*")
        and has(q, "machines?")
    ):
        rank = True
    by_machine = (
        len(ids) > 1
        or rank
        or has(q, r"par machine|chaque machine|compare\w*|les machines|quelles machines")
    )
    if rank and len(ids) == 1 and not avg and not high and not low:
        return None
    if (series or len(fields) > 1) and (rank or avg or high or low):
        return None
    if has(
        q,
        r"mediane?|variance|ecart|somme|total|difference|combien|nombre|"
        r"distribution|variation|quantile|correlation|par type",
    ):
        return None
    if has(q, "historique|toutes les mesures") and not (avg or high or low or rank):
        series = True
    if (
        fields == ["probability"]
        and rank
        and not (history or day or avg or ids or low or has(q, "max|maximum|maximal|pic"))
    ):
        limit = limit_for(q, 5)
        if 1 <= limit <= 10:
            return snapshot("risk_ranking", limit=limit)
        return None
    if rank and (len(fields) != 1 or fields[0] in ("state", "machine_type", "model_version")):
        return None
    if latest and day:
        return None
    if len(ids) == 1 and not rank and has(q, "quelle machine|quelles machines"):
        return None
    if not fields or (len(fields) > 1 and has(q, "compare|deux|une seule")):
        return None
    if (avg or high or low) and any(
        f in fields for f in ("state", "machine_type", "model_version")
    ):
        return None
    aggregate = not latest and (avg or high or low or (rank and (day or history)))
    if avg and (high or low) and not rank and not has(q, "minimum|min|maximum|max"):
        return None
    if not ids and not aggregate:
        by_machine = True
    if day and not aggregate:
        series = True
    if not aggregate and not series and history and not latest:
        if len(ids) == 1 and not rank:
            series = True
        else:
            return None
    view = "readings" if aggregate or series else "latest_readings"
    prefix = ["machine_id"] if by_machine else []
    if series:
        prefix.append("measured_utc")
    specs = []
    if aggregate:
        if avg:
            specs.append("AVG")
        if low and (not avg or has(q, "minimum|min|minimale?")):
            specs.append("MIN")
        if high and (not avg or has(q, "maximum|max|maximale?")):
            specs.append("MAX")
        if not specs:
            specs.append("MAX")
    if (rank and len(specs) > 1) or (latest and avg):
        return None
    cols = [f"{op}({fields[0]})" for op in specs] if specs else fields[:]
    if has(q, "celsius|degres") and any(f in fields for f in ("air_k", "process_k")):
        cols = [
            f"({c} - 273.15) AS {c.replace('(', '_').replace(')', '')}_celsius" if "_k" in c else c
            for c in cols
        ]
    caption = "Mesures chronologiques" if series else "Dernière mesure enregistrée"
    if aggregate:
        caption = "Statistiques par machine" if by_machine else "Statistiques des mesures"
    if "process_k" in fields and not has(q, "processus|process|procede"):
        caption += " · température du processus"
    sql = "SELECT " + ", ".join(prefix + cols) + " FROM " + view + " WHERE 1=1"
    sql += day_clause(day, "measured_utc") + ids_clause(ids)
    if rank:
        sql += f" AND {fields[0]} IS NOT NULL"
    if aggregate and by_machine:
        sql += " GROUP BY machine_id"
    if series:
        sql += " ORDER BY measured_utc " + (
            "DESC" if has(q, "plus recent au plus ancien") else "ASC"
        )
    elif rank:
        asc = has(q, r"croissant\w*") or low and not has(q, r"decroissant\w*")
        sql += " ORDER BY 2 " + ("ASC" if asc else "DESC") + ", machine_id"
        sql += f" LIMIT {limit_for(q, 200)}"
    elif by_machine:
        sql += " ORDER BY machine_id"
    return calculate(sql, caption, day, ids)


def knowledge(q, ids):
    """Citer des passages du dépôt local, laisser le reste au RAG métier."""
    topic = None
    source = "platform.md"
    if has(q, RATE) and has(q, FAIL):
        return None
    if has(q, "shap|explicabilite"):
        topic = "Une explication SHAP"
    elif has(q, "cause\\w*|pourquoi") and ids and has(q, FAIL):
        topic = "Les événements de panne"
    elif (
        has(q, "pourquoi")
        and has(q, "pas|absent\\w*|aucun\\w*|manqu\\w*|null")
        and has(q, "scores?|predictions?")
    ):
        topic = "Les machines en panne"
    elif not ids and has(q, "ai4i|mecanismes?|causes?|provoquer|conditions|puissance mecanique"):
        source = "ai4i.md"
        topic = (
            "La documentation décrit"
            if has(q, "cause\\w*|provoquer|conditions|mecanismes?")
            else "AI4I contient"
        )
        if "puissance mecanique" in q:
            topic = "La puissance mécanique"
    elif not ids and has(
        q,
        r"signifi\w*|defini\w*|c est quoi|interpret\w*|explique\w*|comment|"
        r"difference|sert|certitude",
    ):
        if has(q, "seuils?|scores?|risque|alertes?|predictions?"):
            topic = "L'API de scoring"
        elif has(q, "kelvins?|celsius"):
            topic = "Une température"
        elif has(q, "simulat\\w*|pannes?"):
            topic = "Les événements de panne"
    if not topic:
        return None
    path = Path(__file__).resolve().parents[1] / "maintenance" / "knowledge" / source
    if not path.is_file():
        return None
    paragraphs = path.read_text(encoding="utf-8").split("\n\n")
    snippet = next((part for part in paragraphs if part.startswith(topic)), "")
    if not snippet:
        return None
    if source == "ai4i.md":
        snippet = (
            "Données synthétiques AI4I. "
            + snippet
            + "\nCes règles ne prouvent pas une cause physique."
        )
    if ids and topic == "Les événements de panne":
        snippet += "\nLa cause physique individuelle n’est pas établie."
    return reply(snippet.strip(), "knowledge", sources=["maintenance/knowledge/" + source])


def local_answer(question, selected_machine=None):
    q = canonical(question)
    if check_injection(question)[0] or check_injection(q)[0] or has(q, FORBIDDEN):
        return reply(
            "Consultation en lecture seule. Je ne modifie ni les machines ni les données.",
            "unsupported",
        )
    if has(q, "prochaine panne|panne physique|va tomber|tombera|quand va|demain|dans le futur"):
        return reply(
            "Le score ne donne ni date de panne future ni diagnostic physique. "
            "Vous pouvez demander le dernier score enregistré.",
            "unsupported",
        )
    if q in {"bonjour", "salut", "hello", "bonsoir", "aide", "merci", "help", "que peux tu faire"}:
        return reply(
            "Bonjour ! Essayez « Taux de panne aujourd’hui », « Compare le couple "
            "moyen de "
            "M1 et M2 » ou « Comment interpréter le seuil ? »."
        )
    if has(q, "session precedente|toutes les sessions|autres sessions|anciennes sessions"):
        return reply("Seule la dernière session simulée est consultable.", "unsupported")
    ids = list(dict.fromkeys(i.upper() for i in re.findall(r"\bm[0-9]{3}\b", q)))
    if not ids and has(q, "cette machine|machine selectionnee|celle ci|cet equipement"):
        if not selected_machine:
            return reply("Quelle machine voulez-vous consulter ?", "clarification")
        ids = [selected_machine.upper()]
    if not ids and has(
        q,
        r"rollback|modele precedent|version precedente|revenir au modele|"
        r"runbook|mlflow|kserve|argo cd|kubeflow|grafana|prometheus|dvc|github "
        r"actions|qdrant|knative|kubernetes|docker|ragas|readme|adr",
    ):
        try:
            from assistant_api import AssistantQuestion, ask_assistant

            result = ask_assistant(AssistantQuestion(question=question.casefold()))
            return {**result, "engine": "project_rag"}
        except Exception:
            return reply(
                "Documentation du projet indisponible. Vérifiez Qdrant et Ollama.",
                "unavailable",
                engine="project_rag",
            )
    if has(q, "quel modele|quelle version|version du modele|le modele") and has(
        q, "deploye|deploie|deployee|servi|servie|en production|utilise|utilisee|actuelle|actuel"
    ):
        if not ids and not has(q, "hier|ancien|avant|demain|precedent|pourquoi|comment|procedure"):
            try:
                from assistant_api import AssistantQuestion, ask_assistant

                return ask_assistant(
                    AssistantQuestion(
                        question="Quelle version du modèle est déployée actuellement ?"
                    )
                )
            except (ImportError, HTTPException):
                return reply(
                    "Version en ligne indisponible. Pour le modèle enregistré, demandez "
                    "« Version du modèle à la dernière mesure de M1 ».",
                    "unavailable",
                )
        return None
    if has(
        q,
        r"consommations?|conso|kwh|kilowattheures?|courant electrique|pression|"
        r"vibrations?|humidite|tension electrique",
    ):
        if has(q, "consommations?|conso|kwh|kilowattheures?"):
            return None
        return reply(
            "Mesure indisponible. Le parc relève les températures, le couple, l’usure "
            "et la vitesse de rotation.",
            "unsupported",
        )
    document = knowledge(q, ids)
    if document:
        return document
    if not has(q, RATE) and has(
        q,
        r"pourquoi|causes?|conseils?|comment|explique\w*|repar\w*|defini\w*|"
        r"signifi\w*|recommand\w*|prevoir|predictive|qui es tu|c est quoi un",
    ):
        return None
    try:
        day, q = extract_day(q)
    except ValueError:
        return reply(
            "Indiquez une seule date valide, par exemple 15/01/2026 (UTC).", "clarification"
        )
    if re.search(r"\bavant hier\b", canonical(question)):
        return reply("Précisez la date du relevé en UTC.", "clarification")
    rate = has(q, RATE)
    if has(
        q,
        r"dernieres? \d+|derniers? \d+|precedent\w*|cycle \d+|premier\w*|"
        r"recentes?|seconde\w*|par heure|par cycle|par tranche|en fonction de|"
        r"evolutif|tendance|evolu\w* par|critique\w*|derive|drift|depuis "
        r"combien|duree|temps passe|frequence|intervalle|sous le seuil|en "
        r"dessous|sans prediction|respectivement|ne fonctionne\w*|a l arret",
    ):
        return None
    if has(
        q,
        "type [lmh]|modele [0-9]+|ni|ne pas|pas de|non actives?|en dehors|pas "
        "en|sauf|hors|sans|ne sont|par type|uniquement de type|produit|"
        "uniquement les|entre les|premiere|echec|prochain|mauvais",
    ):
        return None
    if (
        has(
            q,
            r"utilise\w*|deploiement|deploie\w*|performance\w*|precision|rappel|"
            r"pourrait|pourront|devoir|dois|devrais|peut on|faut il|recommande\w*|"
            r"inspection|reparer|reparation|cout|prix|consigne\w*|securite|"
            r"critiques?|ameliorer|estime\w*|qu est ce|c est quoi",
        )
        and not rate
    ):
        return None
    if has(q, "depuis") and not has(q, "depuis le debut de la session"):
        return None
    if (
        has(q, r"quand|dates?|horodatages?|a quelle heure")
        and not has(q, FAIL)
        and not has(q, "horodatages?")
    ):
        return None
    if has(
        q,
        r"semaine|mois|annee|matin|soir|avant hier|heures?|derniers jours|"
        r"depuis hier|entre le|depuis le \d+|jours|minute[s]?|par jour|" + "|".join(MONTHS),
    ) or (day and has(q, "depuis|avant|apres")):
        if rate:
            return reply(
                "Indiquez une journée UTC ou la session entière pour ce taux.", "clarification"
            )
        return None
    if (
        not rate
        and not has(q, "couple|vitesse|usure|temperature|maintenance|fonctionnement|panne")
        and has(q, r"seuils?|alertes?|alarmes?")
        and has(q, r"depasse\w*|au dessus|franchi\w*|attein\w*|alertes?|alarmes?")
        and not has(q, "sous|inferieur|jamais|moins|strictement|pas|en dessous|plus de")
        and not re.search(r"\b\d+", q)
    ):
        historical = bool(day) or has(q, HISTORY) or has(q, "ont|ayant|a depasse|sur toute")
        view = "readings" if historical else "latest_readings"
        if has(q, "combien|nombre"):
            cols = (
                "COUNT(*) AS mesures"
                if has(q, "mesures?|alertes?|fois") and not has(q, "machines?")
                else "COUNT(DISTINCT machine_id) AS machines"
            )
        else:
            cols = "DISTINCT machine_id" if historical else "machine_id, probability, threshold"
        return calculate(
            f"SELECT {cols} FROM {view} WHERE prediction=1"
            + ids_clause(ids)
            + day_clause(day, "measured_utc"),
            "Seuil atteint ou dépassé"
            + (" sur la période" if historical else " au dernier relevé"),
            day,
            ids,
        )
    numbers = re.sub(r"\b(?:top|les) \d{1,3}\b|entre 0 et 1", "", q)
    if re.search(r"\b\d+|\bm\d{4,}\b|[<>=]", numbers):
        if has(q, r"\d+ h|[0-9]+h[0-9]*|cycle|\w*heure\w*|type|modele|taux"):
            return None
        return numeric_filter(q, day, ids, has(q, "combien|nombre|nb"))
    if (
        has(q, FAIL)
        and not rate
        and not requested_fields(q)
        and wants_failure_ranking(q)
        and not has(q, "maintenance|fonctionnement|sans|sauf|jamais|risque|duree|par jour")
    ):
        return failure_ranking(q, day, ids)
    if (
        has(
            q,
            r"plus de|moins de|au dessus|au dessous|superieur\w*|inferieur\w*|"
            r"depasse\w*|entre|sauf|sans|hors|filtre\w*|uniquement de type|de type|"
            r"en dehors|pas en|ne sont|different\w* de|moitie|au dela|par heure",
        )
        and "entre 0 et 1" not in q
    ):
        return None
    latest = has(q, LATEST)
    history = has(q, HISTORY)
    count = has(q, "combien|nombre|compte|total|denombre|effectif|nb")
    fields = requested_fields(q)
    failure = has(q, FAIL)
    if rate:
        if not (ids or fields or day or history or failure) and has(
            q, "fonctionnement|marche|maintenance|actives?"
        ):
            status = "maintenance" if has(q, "maintenance") else "running"
            if status == "maintenance" and has(q, "fonctionnement|marche|actives?"):
                return None
            label = "en maintenance" if status == "maintenance" else "en fonctionnement"
            sql = (
                f"SELECT COUNT(CASE WHEN state='{status}' THEN 1 END) AS concernees, "
                "COUNT(*) AS total FROM latest_readings"
            )
            result = query_data(sql)
            n = result["rows"][0]["concernees"]
            total = result["rows"][0]["total"]
            if not total:
                return reply("Aucune mesure disponible. Taux indisponible.")
            percent = f"{100 * n / total:.2f}".replace(".", ",")
            return reply(
                f"Au dernier relevé simulé, {n} sur {total} machines {label} "
                f"({percent} %). Ce calcul porte sur les machines, pas sur la durée.",
                evidence=result,
                query=sql,
            )
        if (
            failure
            and not fields
            and not has(
                q,
                "maintenance|fonctionnement|par machine|par cycle|frequence|duree|"
                "temps|par rapport",
            )
        ):
            if len(ids) == 1:
                return reply(
                    "Pour une machine, souhaitez-vous le nombre de pannes ou la part "
                    "des relevés en panne ? Pour le parc, demandez le taux de panne.",
                    "clarification",
                )
            scope = "latest" if latest else ("session" if history or day else "both")
            return failure_rate(scope, day, ids)
        return None
    if (
        not ids
        and not day
        and not fields
        and re.fullmatch(
            r"(?:(?:donne|donner|affiche|afficher|fais|fait|quel est|quelle est|"
            r"montre) "
            r"(?:moi )?)?(?:un |une |le |la )?(?:resume|bilan|synthese|situation|"
            r"vue d ensemble)"
            r"(?: du parc| des machines| de la session| de la flotte| global)?",
            q,
        )
    ):
        if "bilan" in q or "session" in q:
            from maintenance_tools import session_report

            return session_report()
        return snapshot("fleet_summary")
    if (
        not ids
        and not day
        and re.fullmatch(
            r"(?:quel est |donne moi |affiche )?(?:l )?(?:etat|statut)(?: actuel| "
            r"global)? "
            r"(?:du parc|des machines|de la flotte)",
            q,
        )
    ):
        return snapshot("fleet_summary")
    if (
        len(ids) > 1
        and has(q, r"compare\w*|comparaison")
        and not (day or history or count or fields or failure)
    ):
        return calculate(
            "SELECT machine_id, state, air_k, process_k, rpm, torque_nm, wear_min, "
            "probability "
            "FROM latest_readings WHERE 1=1" + ids_clause(ids) + " ORDER BY machine_id",
            "Comparaison au dernier relevé",
        )
    if (
        len(ids) == 1
        and not day
        and not history
        and not count
        and not fields
        and not failure
        and not has(q, "maintenance|fonctionnement|marche")
        and (
            q == ids[0].lower()
            or has(
                q,
                "fiche|details?|mesures?|informations?|infos?|resume|donnees|bilan|"
                "situation|compare",
            )
        )
    ):
        return snapshot("machine_details", machine_id=ids[0])
    states = []
    if failure and "probability" not in fields:
        states.append("failed")
    if has(q, "maintenance|intervention\\w*"):
        states.append("maintenance")
    if has(q, "fonctionnement|marche|actives?|operationnelles?|tournent|fonctionnent|service"):
        states.append("running")
    if len(states) > 1 or (states and fields and fields != ["state"]):
        return None
    if states:
        if has(q, "en panne|en maintenance|en fonctionnement") and has(q, "au total") and not day:
            history = has(q.replace("au total", ""), HISTORY)
        if has(
            q,
            "classement|plus souvent|moins souvent|combien de mesures|par machine|"
            "les plus|top|par jour",
        ):
            return None
        state = states[0]
        if not latest and (
            history
            or day
            or has(q, "quand|date|fois|derniere panne|recensees?")
            or (failure and count and not has(q, "machines?|en panne|equipements?"))
        ):
            return incident_query(q, day, ids, state, count)
        if day or has(q, "duree|temps|depuis|plus|classement|souvent|frequence"):
            return None
        if ids and not count:
            return metric_query(q, day, ids, ["state"], True, False)
        cols = "COUNT(*) AS machines" if count else "machine_id"
        order = "" if count else " ORDER BY machine_id"
        label = {
            "failed": "en panne",
            "running": "en fonctionnement",
            "maintenance": "en maintenance",
        }[state]
        return calculate(
            f"SELECT {cols} FROM latest_readings WHERE state='{state}'" + ids_clause(ids) + order,
            f"Machines {label} au dernier relevé",
            ids=ids,
        )
    if fields:
        if has(q, "deploie|deployee|servi|servie|en production|production|installer"):
            return None
        if fields == ["probability"] and ids and has(q, "actuel|actuellement|maintenant|recent"):
            if len(ids) == 1 and not day and not history:
                return snapshot("machine_details", machine_id=ids[0])
            return None
        return metric_query(q, day, ids, fields, latest, history)
    if (
        not ids
        and not day
        and not count
        and re.fullmatch(
            r"(?:(?:affiche|liste|donne)(?: moi)? )?(?:la liste des |les |quelles "
            r"sont les )?machines(?: du parc)?",
            q,
        )
    ):
        return calculate(
            "SELECT machine_id, state FROM latest_readings ORDER BY machine_id",
            "Parc au dernier relevé",
        )
    if count and not has(q, "par machine|par cycle|par type|par jour|evenements?|chaque"):
        if has(q, "machines?|equipements?") and not has(q, "predictions?"):
            cols = "COUNT(DISTINCT machine_id) AS machines"
        elif has(q, "predictions?"):
            cols = "COUNT(probability) AS predictions"
        elif has(q, "mesures?|releves?|observations?"):
            cols = "COUNT(*) AS mesures"
        elif has(q, "cycles?"):
            cols = "COUNT(DISTINCT measured_at) AS cycles"
        else:
            return None
        return calculate(
            f"SELECT {cols} FROM readings WHERE 1=1"
            + day_clause(day, "measured_utc")
            + ids_clause(ids),
            "Total enregistré",
            day,
            ids,
        )
    return None


def try_local(question, selected_machine):
    try:
        return local_answer(question, selected_machine)
    except (sqlite3.DatabaseError, ValueError, HTTPException, OSError):
        return reply("Consultation indisponible. Vérifiez la base et les mesures de la simulation.")
