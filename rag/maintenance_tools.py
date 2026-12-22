"""Fonctions métier en lecture seule pour l'assistant de maintenance."""

STATE_LABELS = {
    "running": "en fonctionnement simulé",
    "failed": "en panne simulée",
    "maintenance": "en maintenance simulée",
}


def fleet_summary(snapshot):
    machines = snapshot["machines"]
    counts = {state: sum(m["simulated_state"] == state for m in machines) for state in STATE_LABELS}
    fresh = [m for m in machines if not m["stale"]]
    alerts = sum(m["prediction"] == 1 for m in fresh)
    stale = len(machines) - len(fresh)
    missing = sum(m["simulated_state"] == "running" and m["probability"] is None for m in fresh)

    answer = (
        f"Le parc simulé comprend {len(machines)} machines : "
        f"{counts['running']} en fonctionnement, "
        f"{counts['failed']} en panne simulée et "
        f"{counts['maintenance']} en maintenance simulée. "
        f"{alerts} dernière(s) prédiction(s) récente(s) atteignent le seuil du modèle."
    )
    if stale:
        answer += f" Attention : {stale} machine(s) ont des mesures anciennes."
    if missing:
        answer += f" {missing} machine(s) actives n'ont pas de prédiction disponible."
    if snapshot["run"]["status"] != "running":
        answer += " La simulation n'est plus en cours."

    return {
        "answer": answer,
        "facts": {
            "machines": len(machines),
            **counts,
            "above_threshold": alerts,
            "stale": stale,
            "missing_predictions": missing,
        },
    }


def risk_ranking(snapshot, limit=5):
    if not isinstance(limit, int) or isinstance(limit, bool) or not 1 <= limit <= 10:
        raise ValueError("Le classement doit contenir entre 1 et 10 machines.")

    eligible = [
        m
        for m in snapshot["machines"]
        if not m["stale"] and m["simulated_state"] == "running" and m["probability"] is not None
    ]
    ranked = sorted(eligible, key=lambda m: (-m["probability"], m["machine_id"]))[:limit]

    if not ranked:
        return {
            "answer": "Aucune prédiction récente de machine en fonctionnement n'est disponible.",
            "facts": {"ranking": [], "eligible_machines": 0},
        }

    lines = ["Voici les scores les plus élevés parmi les machines actives avec données récentes :"]
    for position, machine in enumerate(ranked, start=1):
        probability = machine["probability"]
        threshold = machine["threshold"]
        verdict = "seuil atteint" if machine["prediction"] == 1 else "sous le seuil"
        lines.append(
            f"{position}. {machine['machine_id']} : {probability:.2%} "
            f"({verdict}, seuil {threshold:.2%}, modèle {machine['model_version']})."
        )
    lines.append("Ce classement compare des scores prédits ; il ne constate pas des pannes.")
    return {
        "answer": "\n".join(lines),
        "facts": {"ranking": ranked, "eligible_machines": len(eligible)},
    }


def machine_details(snapshot, machine_id):
    machine_id = machine_id.upper()
    machine = next(
        (m for m in snapshot["machines"] if m["machine_id"] == machine_id),
        None,
    )
    if machine is None:
        return {
            "answer": f"La machine {machine_id} est absente de la simulation consultée.",
            "facts": {"machine": None},
        }

    state = STATE_LABELS.get(machine["simulated_state"], machine["simulated_state"])
    lines = [
        f"{machine_id} est {state}.",
        f"Dernière mesure : {machine['measured_at']}.",
    ]
    if machine["stale"]:
        lines.append("Attention : ces mesures sont anciennes.")
    if machine["probability"] is None:
        lines.append("Aucune prédiction n'est associée à cette dernière mesure.")
    else:
        lines.append(
            f"Score enregistré : {machine['probability']:.2%}, "
            f"seuil : {machine['threshold']:.2%}, "
            f"modèle : {machine['model_version']}."
        )
    lines.append("Mesures simulées :")
    for name, value in machine["features"].items():
        formatted = f"{value:.2f}" if isinstance(value, (float, int)) else str(value)
        lines.append(f"• {name} : {formatted}")

    return {"answer": "\n".join(lines), "facts": {"machine": machine}}


def run_tool(action, snapshot, machine_id=None, limit=5):
    if action == "fleet_summary":
        result = fleet_summary(snapshot)
    elif action == "risk_ranking":
        result = risk_ranking(snapshot, limit)
    elif action == "machine_details":
        if not machine_id:
            raise ValueError("Un identifiant de machine est nécessaire.")
        result = machine_details(snapshot, machine_id)
    else:
        raise ValueError("Fonction métier non autorisée.")

    return {
        **result,
        "data_origin": "simulation",
        "checked_at": snapshot["checked_at"],
        "run_id": snapshot["run"]["run_id"],
        "action": action,
    }
