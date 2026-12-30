"""Consultation de l'état du parc à partir du même relevé que le tableau."""

import re
import sqlite3

from fastapi import HTTPException

from maintenance_api import overview
from rotorwatch import has, reply


LABELS = {
    "failed": "en panne",
    "maintenance": "en maintenance",
    "running": "en fonctionnement",
    "stopped": "à l’arrêt",
}

STOP = (
    r"(?:en|a l|a|en etat d) arrets?|arretees?|stoppees?|immobilisees?|"
    r"inactives?|non (?:actives?|operationnelles?|fonctionnelles?)|indisponibles?|"
    r"(?:ne )?(?:fonctionne(?:nt)?|tourne(?:nt)?|marche(?:nt)?) (?:pas|plus)|"
    r"(?:ne sont|n est|sont|est) (?:pas|plus) (?:en marche|en fonctionnement|actives?)"
)

PATTERNS = {
    "stopped": STOP,
    "failed": r"(?:en )?panne|defaillantes?|en defaillance",
    "maintenance": r"(?:en )?maintenance|en reparation",
    "running": r"en (?:fonctionnement|marche|service)|actives?|operationnelles?|fonctionnent|tournent|marchent",
}


def intent(text):
    # Conserver le sens de la négation avant de reconnaître les mots positifs.
    text = re.sub(
        r"\b(?:en panne ou en maintenance|en maintenance ou en panne)\b", "a l arret", text
    )
    text = re.sub(
        r"\b(?:a l|en) arrets? (?:pour|en|a cause d une) (panne|maintenance)\b", r"en \1", text
    )
    if has(
        text,
        r"(?:ne sont|n est|sont|est) (?:pas|plus) (?:en panne|en maintenance|a l arret|en arret)",
    ):
        return None
    for key, pattern in PATTERNS.items():
        match = re.search(rf"\b(?:{pattern})\b", text)
        if match:
            rest = (text[: match.start()] + " " + text[match.end() :]).strip()
            break
    else:
        return None
    rest = re.sub(
        r"\b(?:en ce moment|a present|tout de suite|a cet instant|"
        r"au dernier (?:releve|enregistrement)|(?:selon|a) (?:leur|la) derniere mesure|"
        r"du parc|de la flotte|en cours|au total|en ce temps|y a t il|est ce que|"
        r"s il (?:te|vous) plait|machine selectionnee|cette machine|celle ci)\b",
        " ",
        rest,
    )
    allowed = (
        r"bonjour|salut|bonsoir|hello|merci|svp|stp|peux|tu|pouvez|vous|pourrais|"
        r"donne|donner|donnez|montre|montrez|montrer|affiche|afficher|affichez|"
        r"liste|lister|listez|cite|citer|indique|indiquer|dis|dire|moi|me|"
        r"je|veux|voudrais|souhaite|voir|avoir|savoir|connaitre|toutes?|"
        r"combien|compte|compter|nombre|total|effectif|de|des|les|la|le|du|d|l|"
        r"quelle?s?|quels?|lesquelles|laquelle|qui|sont|est|machines?|unites?|"
        r"actuellement|maintenant|encore|simulees?|simule|seulement|identifiants?|"
        r"uniquement|m[0-9]{3}|elle|il|y|a|t"
    )
    if not all(re.fullmatch(allowed, token) for token in rest.split()):
        return None
    if (
        key == "failed"
        and not has(text, r"en panne|defaillantes?|en defaillance")
        and not has(text, "machines?")
    ):
        return None
    count = has(text, "combien|nombre|compte|compter|total|effectif")
    if count and key == "failed" and not has(text, "machines?|unites?|en panne|defaillantes?"):
        return None
    return key, count


def current_fleet(scope, day, ids):
    # Ne jamais convertir une période, un filtre inconnu ou une commande en état actuel.
    if has(
        scope, r"arreter|arretez|stoppe|stopper|stoppez|coupe|eteins|mets?|mettre|mise a l arret"
    ):
        return reply("Consultation en lecture seule. Je ne commande aucune machine.", "unsupported")
    parsed = None if day else intent(scope)
    if not parsed:
        if has(scope, STOP) and not has(scope, "plus d arrets pour panne"):
            return reply(
                "Parlez-vous du dernier relevé du parc ou des pannes sur une période ? "
                "Au dernier relevé, les arrêts regroupent panne et maintenance.",
                "clarification",
            )
        return None
    key, count = parsed
    try:
        data = overview()
    except (HTTPException, OSError, ValueError, KeyError, TypeError, sqlite3.Error):
        return reply(
            "Dernier relevé indisponible. Impossible de confirmer l’état des machines.",
            "unavailable",
        )
    machines = {m["machine_id"]: m for m in data["machines"]}
    if not machines:
        return reply(
            "Aucune mesure dans cette session. L’état du parc est indisponible.", "unavailable"
        )
    if ids:
        missing = [mid for mid in ids if mid not in machines]
        if missing:
            return reply("Aucune mesure disponible pour " + ", ".join(missing) + ".", "unavailable")
        machines = {mid: machines[mid] for mid in ids}
    states = {mid: m["simulated_state"] for mid, m in machines.items()}
    if any(s not in ("running", "failed", "maintenance") for s in states.values()):
        return reply("État incomplet. Impossible de confirmer la liste.", "unavailable")
    wanted = {"failed", "maintenance"} if key == "stopped" else {key}
    hits = sorted(mid for mid, state in states.items() if state in wanted)
    n = len(hits)
    total = len(states)
    label = LABELS[key]
    if len(ids) == 1 and not count:
        mid = ids[0]
        actual = LABELS[states[mid]]
        line = f"{mid} est {actual}."
        if key == "stopped" and hits:
            line = f"{mid} est à l’arrêt ({actual})."
    elif not hits:
        line = f"Aucune machine {label} au dernier relevé (0 sur {total})."
        if all(s == "running" for s in states.values()):
            line += (
                f" Les {total} machines sont en fonctionnement."
                if total > 1
                else " La machine fonctionne."
            )
        elif key == "failed" and "maintenance" in states.values():
            under = sorted(mid for mid, s in states.items() if s == "maintenance")
            line += " En maintenance uniquement : " + ", ".join(under) + "."
    else:
        names = [f"{mid} ({LABELS[states[mid]]})" if key == "stopped" else mid for mid in hits]
        unit = "machine" if n == 1 else "machines"
        line = f"{n} {unit} {label} sur {total}."
        if not count:
            line += " " + ", ".join(names) + "."
        if has(scope, "seulement les identifiants|uniquement les identifiants"):
            line = ", ".join(hits)
    if hits or ids:
        line = "Dernier relevé simulé · " + line
    run = data["run"]
    stale = sum(bool(m["stale"]) for m in machines.values())
    if run["status"] != "running":
        line += "\nSimulation terminée ou arrêtée. Résultat historique."
    elif stale:
        line += f"\nMesures anciennes pour {stale} machine(s) sur {total}."
    rows = [{"machines": n}] if count else [{"machine_id": mid} for mid in hits]
    evidence = {
        "rows": rows,
        "truncated": False,
        "run_id": run["run_id"],
        "simulation_status": run["status"],
        "checked_at": data["checked_at"],
        "simulation_started_at": run["started_at"],
        "timezone": "UTC",
        "data_origin": "simulation",
        "states": states,
        "matching_states": sorted(wanted),
        "measured_machines": total,
        "stale": stale,
    }
    return reply(line, evidence=evidence)
