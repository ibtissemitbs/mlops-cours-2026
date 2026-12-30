"""Alertes de la session en cours. Même source en lecture seule que le tableau de bord."""
import math
import re
import sqlite3
from datetime import datetime

from fastapi import HTTPException

from guardrails import check_injection
from maintenance_api import overview
from rotorwatch import FORBIDDEN, canonical, has

SENSORS = (
    ("Process temperature [K]", "température du processus", "K"),
    ("Torque [Nm]", "couple", "Nm"),
    ("Tool wear [min]", "usure", "min"),
    ("Rotational speed [rpm]", "rotation", "tr/min"),
    ("Air temperature [K]", "température de l’air", "K"),
)


def risk_intent(question):
    """Reconnaître les demandes portant sur le parc actif, sans absorber les filtres métier."""
    q = canonical(question)
    if check_injection(question)[0] or check_injection(q)[0] or has(q, FORBIDDEN):
        return None
    if re.search(r"[\d<≤]", q) or has(q, (
        r"hier|aujourdhui|demain|depuis|pendant|durant|historique|session|precedent\w*|"
        r"ancien\w*|deja|dernieres|semaine|mois|jours?|heures?|minutes?|matin|soir|"
        r"avant|apres|evolution|ont depasse|a depasse|ont franchi|avaient|etaient|a atteint|ont atteint|"
        r"sauf|sans|jamais|aucun\w*|ne|non|pas|moins de|sous|dessous|inferieur\w*|"
        r"egal\w* uniquement|strictement egal\w*|entre|moyen\w*|median\w*|par type|type|"
        r"couple|vitesse|temperature|usure|pression|rpm|vibrations?|constructeur|"
        r"cette machine|selectionne\w*|celle ci|ce poste|compare\w*|shap|"
        r"qu est ce|c est quoi|veut dire|explique\w*|signifie\w*|definition|comment|causes?|date|quand|temps restant|"
        r"(?<!tomber )en panne|en maintenance|formation|modele deploye|dataset|mlflow|ai4i|"
        r"pourquoi (?:les|ces) machines|taux|proportion|pourcentage|kwh|execute\w*|commande\w*|code|sql"
    )):
        return None
    q = re.sub(r"\b(seuille|seuile|seuils)\b", "seuil", q)
    q = re.sub(r"\b(machins|mashines|machnes)\b", "machines", q)
    machines = has(q, "machines?|equipements?|postes?|parc")
    priority = (
        has(q, r"priorite\w*|prioritaire\w*|en premier|d abord|urgence|priorise\w*")
        and (has(q, r"inspect\w*|inspection\w*|control\w*|verifi\w*|interven\w*|intervention\w*|surveill\w*|maintenance") or
             (machines and has(q, r"prioritaires?|prioriser")))
    ) or (machines and has(q, r"inspecter|controler|verifier")
          and has(q, r"quelle|laquelle|quel|kel|dois|faut"))
    inclusive = has(q, r"egal\w*|attein\w*|au seuil ou|a partir du seuil") or "≥" in q or ">=" in q
    greater = has(q, r"superieur\w*|depass\w*|au dessus|au dela|plus (?:haut|eleve)\w* que|franchi\w*|exced\w*") or ">" in q
    if has(q, "seuil") and not priority:
        if not (machines or has(q, "scores?|risques?|probabilites?|alertes?")):
            return None
        if inclusive and (greater or has(q, r"attein\w*|a partir du seuil") or "≥" in q or ">=" in q):
            return "alerts"
        if greater and not inclusive:
            return "strict"
        return None
    if priority and has(q, "seuil") and not (greater or inclusive):
        return None
    if priority:
        return "priority_strict" if greater and not inclusive and has(q, "seuil") else "priority"
    if (has(q, r"pannes?|defaillances?") and has(q, r"predit\w*|prevu\w*|anticipe\w*|prevoi\w*|predictions?")
        and not has(q, r"combien|nombre|taux|pourquoi|criteres?|facteurs?|conditions?|types?|raisons?|origines?|est ce|precision|rappel|validation|entrainement|test|comparaison|classement|top")
        and (machines or has(q, r"pannes|defaillances|liste|quelles|affiche"))):
        return "alerts"
    if has(q, r"alertes? predictives?|alertes? (?:de )?risque|alertes? (?:ml|actives)") or (
        machines and has(q, r"en alerte|risque(?:nt)? (?:t elles |t elle |elles |elle )?de (?:tomber|subir|connaitre)|"
                         r"risque(?:nt)? (?:une |la )?(?:panne|defaillance)|(?:a|en) risque(?: de panne)?|"
                         r"risque (?:eleve|critique)|menacees? de panne")
        and not has(q, r"plus|classe\w*|top|combien|nombre")
    ):
        return "alerts"
    return None


def _number(value):
    return type(value) in (int, float) and math.isfinite(value)


def _recent(timestamp, checked, seconds):
    if not timestamp:
        return False
    try:
        stamp = datetime.fromisoformat(timestamp)
        return stamp.tzinfo is not None and 0 <= (checked - stamp).total_seconds() <= seconds
    except (TypeError, ValueError, OverflowError):
        return False


def _pct(value):
    return f"{value * 100:.2f}".replace(".", ",") + " %"


def risk_answer(question):
    intent = risk_intent(question)
    if not intent:
        return None
    priority = intent.startswith("priority")
    strict = intent.endswith("strict")
    result = {
        "blocked": False, "engine": "local", "mode": "analytics",
        "intent": intent, "sources": ["Simulation · dernier relevé du parc"],
        "evidence": {"rows": [], "comparison": ">" if strict else ">="},
    }
    evidence = result["evidence"]

    def finish(answer, unavailable=False):
        if unavailable:
            result["mode"] = "unavailable"
        return dict(result, answer=answer)

    try:
        snap = overview()
        run = snap["run"]
        evidence.update(run_id=run["run_id"], checked_at=snap["checked_at"])
        if run["status"] != "running":
            return finish("La dernière simulation est arrêtée. Aucune priorité actuelle ne peut être établie.", True)
        checked = datetime.fromisoformat(snap["checked_at"])
        freshness = max(30, 3 * float(run["interval_seconds"]))
        active = [m for m in snap["machines"] if m["simulated_state"] == "running"]
        if not active:
            msg = "Aucune machine en fonctionnement." if snap["machines"] else "Aucun relevé disponible."
            return finish(msg + " Aucune inspection préventive à classer.", not snap["machines"])
        eligible = []
        for m in active:
            score, limit = m.get("probability"), m.get("threshold")
            if m.get("stale", True) or not _recent(m.get("measured_at"), checked, freshness):
                continue
            if "scored_at" in m and not _recent(m["scored_at"], checked, freshness):
                continue
            if not all(_number(v) and 0 <= v <= 1 for v in (score, limit)):
                continue
            row = {k: m.get(k) for k in ("machine_id", "probability", "threshold", "measured_at",
                                          "scored_at", "model_version")}
            row["features"] = {k: m["features"][k] for k, _, _ in SENSORS
                               if _number((m.get("features") or {}).get(k))}
            eligible.append(row)
    except (HTTPException, sqlite3.Error, OSError, KeyError, TypeError, ValueError, OverflowError, AttributeError):
        return finish("Relevés indisponibles. Je ne peux pas confirmer les alertes du parc.", True)

    matches = sorted((r for r in eligible if (r["probability"] > r["threshold"] if strict
                                             else r["probability"] >= r["threshold"])),
                     key=lambda r: (-r["probability"], r["machine_id"]))
    evidence.update(active=len(active), eligible=len(eligible), count=len(matches))
    if not eligible:
        return finish("Aucun score récent avec seuil valide sur les machines en fonctionnement.", True)
    condition = "strictement supérieur au seuil" if strict else "au moins égal au seuil"
    missing = len(active) - len(eligible)
    suffix = f"\nMachines actives sans relevé récent exploitable avec seuil : {missing}." if missing else ""
    if not matches:
        return finish(f"Aucun score {condition}. Machines actives évaluées : {len(eligible)}." + suffix)
    rows = [r for r in matches if r["probability"] == matches[0]["probability"]] if priority else matches
    evidence["rows"] = rows
    if priority:
        ids = ", ".join(r["machine_id"] for r in rows)
        heading = (f"À inspecter en priorité : {ids}. " +
                   ("Ces machines sont à égalité pour le score le plus élevé." if len(rows) > 1 else
                    "Cette machine en fonctionnement a le score le plus élevé parmi les alertes récentes."))
    else:
        heading = f"Machines en fonctionnement avec un score {condition} : {len(rows)}."
    lines = [heading]
    for r in rows:
        p, t = r["probability"], r["threshold"]
        op = "=" if p == t else ">"
        a, b = _pct(p), _pct(t)
        if p != t and a == b:
            a, b = (str(v).replace(".", ",") for v in (p, t))
        lines.append(f"• {r['machine_id']} — score {a} {op} seuil {b}")
        if priority:
            readings = [f"{label} {r['features'][key]:.2f} {unit}".replace(".", ",")
                        for key, label, unit in SENSORS if key in r["features"]]
            if readings:
                lines.append("Dernier relevé : " + ", ".join(readings) + ".")
    if priority:
        lines.append("Vérifiez l’évolution des mesures et évaluez une inspection préventive. "
                     "Le score ne confirme ni une panne ni sa cause.")
    return finish("\n".join(lines) + suffix)
