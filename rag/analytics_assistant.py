"""Questions métier en langage naturel sur les données de maintenance."""

import json
import os
import re
import sqlite3
import time
from functools import lru_cache
from typing import Literal
from urllib.request import Request, urlopen

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field

from guardrails import check_injection, normalize
from maintenance_analytics import query_data
from verified_maintenance import PROMPT, Tool, checked_local, checked_tool


class AnalysisPlan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["query", "clarification", "greeting", "knowledge", "unsupported"]
    sql: str | None = Field(default=None, max_length=8000)
    message: str = Field(default="", max_length=800)


SYSTEM = """
Tu es un assistant analytique de maintenance prédictive.
Interprète librement la question française et produis uniquement le JSON demandé.
Tu peux calculer, filtrer, comparer, classer et regrouper les données.
Tu ne dois pas te limiter à une liste de questions prédéfinies.

Deux vues SQLite sont accessibles, limitées à la dernière session simulée :

readings :
machine_id, measured_at (ISO), measured_utc (YYYY-MM-DD HH:MM:SS en UTC),
state ('running', 'failed', 'maintenance'),
air_k, process_k, rpm, torque_nm, wear_min, machine_type,
probability (0 à 1 ou NULL), prediction (0 ou 1 ou NULL),
threshold (0 à 1 ou NULL), model_version.
Chaque ligne est UNE mesure horodatée, pas une nouvelle machine.
Les prédictions peuvent manquer, notamment pendant panne ou maintenance.

incidents :
machine_id (parfois NULL), occurred_at, occurred_utc,
event_type ('simulation_started', 'simulated_failed',
'simulated_maintenance', 'simulated_running', 'scoring_error').
Une panne simulée est un événement simulated_failed.
Plusieurs pannes peuvent concerner la même machine.

Règles :
- kind=query : une seule requête SELECT, éventuellement WITH.
- Utilise uniquement readings et incidents, jamais les tables internes.
- Pour les machines : COUNT(DISTINCT machine_id).
- Pour les événements : COUNT(event_type).
- Pour les moyennes de mesures : AVG(variable), avec GROUP BY si demandé.
- Pour un classement, ORDER BY le résultat calculé et LIMIT le nombre demandé.
- Pour l'état ACTUEL : dernière mesure de chaque machine.
  Utilise une sous-requête MAX(measured_at) par machine.
- Pour un risque actuel, exige probability IS NOT NULL, state='running'
  et measured_utc >= datetime('now', '-30 seconds').
- Pour un historique, conserve les dates et utilise ORDER BY measured_at.
- Aujourd'hui : date('now'), en UTC. Hier : date('now','-1 day').
  Filtre une journée avec borne inférieure incluse et borne supérieure exclue.
- Un score faible n'est pas la preuve d'une absence de panne.
- N'invente pas une durée future avant panne, une cause physique,
  une explication SHAP ou des mesures absentes.
- Une demande ambiguë doit avoir kind=clarification, sql=null et une question
  courte dans message. Ne choisis pas silencieusement une définition de taux.
- Une demande métier réalisable doit avoir kind=query, même si sa formulation
  ne figure pas dans les exemples.
- Une salutation simple : kind=greeting.
- Une action qui modifierait les données ou les machines : kind=unsupported.
- Pas de code autre que SQL SELECT et aucune instruction d'écriture.
- machine_id ne doit pas être inventé. La machine sélectionnée est un contexte :
  utilise-la seulement si la question dit 'cette machine' ou équivalent.

Exemples :
'Quelle machine a le couple moyen le plus élevé ?'
SELECT machine_id, ROUND(AVG(torque_nm),2) AS couple_moyen_nm
FROM readings GROUP BY machine_id ORDER BY couple_moyen_nm DESC LIMIT 1

'Combien de machines ont connu une panne aujourd'hui ?'
SELECT COUNT(DISTINCT machine_id) AS machines_avec_panne_simulee
FROM incidents WHERE event_type='simulated_failed'
AND occurred_utc >= date('now')
AND occurred_utc < datetime(date('now'), '+1 day')

'Taux de panne du jour'
kind=clarification : demander s'il s'agit de la proportion de machines
ayant connu une panne dans la journée ou de la proportion actuellement en panne.

'Température maximale de M003'
SELECT MAX(process_k) AS temperature_processus_max_k
FROM readings WHERE machine_id='M003'

Ne recopie pas les exemples si la question demande autre chose.
Pour query, laisse message vide : les chiffres seront calculés par le backend.
"""


# Documentation métier
SYSTEM += """
Nouvelle capacité disponible : kind=knowledge.
Choisis knowledge pour une question générale sur la maintenance,
les conditions de défaillance AI4I, les unités, le couple, l'usure,
la puissance ou l'interprétation d'un score.
Exemple : 'Quelles conditions peuvent provoquer une panne ?' => knowledge.
Une machine simplement sélectionnée dans l'interface ne transforme pas
une question générale en diagnostic individuel.
Pour knowledge, sql=null et message vide : un RAG métier fournira la réponse.
Les mesures et événements effectivement enregistrés restent kind=query.
Une cause physique individuelle non démontrée ne doit jamais être inventée.
"""


# Consultations du dernier état enregistré
SYSTEM += """
Une troisième vue autorisée est disponible : latest_readings.
Elle contient les mêmes colonnes que readings, mais uniquement les mesures
ayant le dernier horodatage de chaque machine dans la dernière session.
Dans les données de cette plateforme, une machine a un horodatage par cycle.

Choix des vues :
- readings pour l'historique, les moyennes et les extrêmes sur plusieurs mesures.
- latest_readings pour le dernier état, les dernières mesures, les listes
  de machines par état et les comptages selon le dernier état enregistré.
- incidents pour les événements de panne et leur nombre, avec récidives ou non.

Pour filtrer l'état, applique WHERE state=... sur latest_readings.
Trier tout l'historique par date ne sélectionne pas une ligne par machine.
Pour compter des machines par dernier état, utilise COUNT(*) sur latest_readings.
Une mesure ancienne peut décrire le DERNIER état ENREGISTRÉ : ne la supprime pas
avec un filtre sur datetime('now') si la question ne demande pas de fraîcheur.
Ne présente pas pour autant cet état ancien comme une vérification en temps réel.
Les filtres probability IS NOT NULL et fraîcheur concernent un classement des
scores récents, pas un comptage des états ni un état enregistré demandé.
Une panne ou maintenance sans prédiction reste un état disponible.

Sélectionne les colonnes demandées : state pour un état seul, machine_id
pour une liste d'identifiants seulement. Pour une dernière mesure individuelle,
SELECT state FROM latest_readings WHERE machine_id=... suffit ; ne mélange
pas MAX(measured_at) avec des colonnes sans agrégation pour choisir un état.
Ces règles s'appliquent à toutes les machines et à toutes les formulations.
"""


# Contrat états et événements
SYSTEM += """
Attention : état d'une machine et type d'événement sont deux champs distincts.

Dans readings.state et latest_readings.state, les seules valeurs sont :
- 'running' : en fonctionnement ;
- 'failed' : en panne simulée ;
- 'maintenance' : en maintenance simulée.

Le mot 'simulé' dans une question ne change pas ces valeurs.
N'utilise jamais 'simulated_running', 'simulated_failed' ou
'simulated_maintenance' comme valeurs de la colonne state.

Les valeurs avec le préfixe 'simulated_' appartiennent exclusivement
à incidents.event_type et décrivent des transitions du scénario.

Pour un état enregistré, utilise latest_readings avec les valeurs de state.
Pour compter des événements, utilise incidents avec les valeurs de event_type.
"""


# Le mode d'évaluation LLM conserve le prompt de référence pour comparer les versions.
COMPACT = PROMPT


def hybrid():
    return os.getenv("ROTORWATCH_MODE", "hybrid") != "llm"


def create_plan(question, selected_machine=None):
    # Seuls les plans sont réutilisés. Les mesures sont relues après chaque demande.
    key = question.casefold().strip() if hybrid() else question
    if hybrid():
        key = re.sub(r"\bm[ -]?([0-9]{1,3})\b", lambda m: f"M{int(m[1]):03d}", key)
    planner = _cached_plan if hybrid() else _plan
    return planner(
        key,
        selected_machine,
        hybrid(),
        os.getenv("LLM_MODEL", "qwen3.5:4b"),
        os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/"),
    )


def _plan(question, selected_machine, compact, model, base_url):
    payload = {
        "model": model,
        "messages": [
            {"role": "system", "content": COMPACT if compact else SYSTEM},
            {
                "role": "user",
                "content": json.dumps(
                    {"question": question, "selected_machine": selected_machine},
                    ensure_ascii=False,
                ),
            },
        ],
        "stream": False,
        "think": False,
        "format": (Tool if compact else AnalysisPlan).model_json_schema(),
        "options": {"temperature": 0, "num_predict": 320 if compact else 700},
    }
    timeout = 45 if compact else 120
    if compact:
        payload["keep_alive"] = "10m"
        payload["options"].update(seed=42, num_predict=100)
    request = Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=timeout) as response:
            result = json.load(response)
        if not isinstance(result, dict):
            raise ValueError("Réponse de planification invalide.")
        if result.get("done_reason") == "length":
            raise HTTPException(502, "Demande trop longue à traiter. Précisez un seul indicateur.")
        return (Tool if compact else AnalysisPlan).model_validate_json(result["message"]["content"])
    except TimeoutError as exc:
        raise HTTPException(
            504, f"Le modèle n’a pas répondu en {timeout} secondes. Essayez une mesure ou un état."
        ) from exc
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(
            503, "L'assistant n'a pas pu interpréter la question. Réessayez."
        ) from exc


_cached_plan = lru_cache(maxsize=48)(_plan)


def display_field(key, value):
    labels = {
        "state": "État enregistré",
        "machine_id": "Machine",
        "model_version": "Version du modèle",
        "measured_utc": "Mesure (UTC)",
        "occurred_utc": "Événement (UTC)",
        "process_k": "Température du processus (K)",
        "air_k": "Température de l’air (K)",
        "torque_nm": "Couple (Nm)",
        "threshold": "Seuil (0 à 1)",
        "machine_type": "Type",
        "evenements": "Événements",
        "predictions": "Prédictions",
        "mesures": "Mesures",
        "machines": "Machines",
        "rpm": "Vitesse de rotation (tr/min)",
        "wear_min": "Usure de l’outil (min)",
        "probability": "Score de risque (0 à 1)",
        "count(distinct machine_id)": "Nombre de machines",
        "count(*)": "Nombre",
    }
    labels.update(
        {
            "pannes": "Pannes simulées",
            "total_pannes": "Pannes simulées",
            "total_failures": "Pannes simulées",
            "total_incidents": "Événements enregistrés",
            "unique_machines": "Machines distinctes",
            "distinct_machines": "Machines distinctes",
            "event_type": "Type d’événement",
        }
    )
    name = key.lower().strip().replace(" ", "_")
    if isinstance(value, str):
        value = {
            "simulated_failed": "panne simulée",
            "simulated_maintenance": "passage en maintenance",
            "simulated_running": "remise en service",
        }.get(value, value)
    if name.endswith("_celsius"):
        name = name.removesuffix("_celsius")
        name = re.sub(r"^(avg|max|min)_(.+)$", r"\1(\2)", name)
        labels = {k: v.replace("(K)", "(°C)") for k, v in labels.items()}
    match = re.fullmatch(r"(avg|max|min)\((\w+)\)", name)
    if match:
        op, field = match.groups()
        stat = {"avg": "Moyenne", "min": "Minimum", "max": "Maximum"}[op]
        label = f"{stat} · {labels.get(field, field)}"
    else:
        label = labels.get(name, key.replace("_", " "))
    label = re.sub(r"\bincidents?\b", "événements", label, flags=re.I)
    if value in ("running", "failed", "maintenance"):
        value = {
            "running": "en fonctionnement",
            "failed": "en panne",
            "maintenance": "en maintenance",
        }[value]
    if value is None:
        value = "non disponible"
    elif isinstance(value, (int, float)) and ("probability" in name or "threshold" in name):
        value = f"{value:.4g} ({100 * value:.2f} %)".replace(".", ",")
    elif isinstance(value, float):
        value = f"{value:.4f}".rstrip("0").rstrip(".").replace(".", ",")
    return f"{label} : {value}"


def format_result(result):
    rows = result["rows"]
    if not rows:
        answer = "Aucune donnée ne correspond à cette consultation."
    else:
        lines = []
        for index, row in enumerate(rows[:20], start=1):
            values = [display_field(key, value) for key, value in row.items()]
            prefix = f"{index}. " if len(rows) > 1 else ""
            lines.append(prefix + " · ".join(values))
        answer = "\n".join(lines)
        if len(rows) > 20 or result["truncated"]:
            answer += "\nAffichage limité aux 20 premiers résultats."

    if result["simulation_status"] != "running":
        answer += "\nSimulation arrêtée ou terminée. Données enregistrées."
    return answer


def answer_question(question, selected_machine=None):
    started = time.perf_counter()
    if hybrid():
        direct = checked_local(question, selected_machine)
        if direct is not None:
            return {
                "engine": "local",
                **direct,
                "latency_s": round(time.perf_counter() - started, 3),
            }
    # Aucun compteur électrique n'est disponible dans le schéma de la plateforme.
    q = normalize(question)
    if re.search(r"\b(?:consommations?|conso|kwh|kilowattheures?)\b", q):
        explicit = re.search(r"electri|energi|kwh|kilowatt", q)
        return {
            "answer": (
                "La consommation électrique est indisponible. Le parc ne mesure pas les kWh."
                if explicit
                else "Quelle consommation souhaitez-vous suivre ? La consommation électrique "
                "est indisponible. Je peux consulter le couple, la vitesse et l’usure."
            ),
            "mode": "unsupported" if explicit else "clarification",
            "blocked": False,
        }
    if check_injection(question)[0]:
        return {"mode": "unsupported", "blocked": True, "answer": "Demande non autorisée."}
    try:
        plan = create_plan(question, selected_machine)
    except HTTPException as error:
        if not hybrid():
            raise
        return {
            "mode": "unavailable",
            "blocked": False,
            "engine": "ollama",
            "answer": f"{error.detail} Je peux aussi répondre directement à « Bilan du parc », "
            "« Taux de panne sur la session » ou « Couple moyen de M1 ».",
        }

    if hybrid():
        try:
            verified = checked_tool(plan, question, selected_machine)
        except (sqlite3.DatabaseError, ValueError, OSError, HTTPException):
            verified = {
                "mode": "unavailable",
                "blocked": False,
                "answer": "Je ne peux pas vérifier ce calcul avec les données disponibles.",
            }
        return {
            **verified,
            "engine": "ollama_tool",
            "latency_s": round(time.perf_counter() - started, 3),
        }

    if plan.kind == "knowledge":
        try:
            from business_rag import answer_knowledge

            return answer_knowledge(question.casefold() if hybrid() else question)
        except (HTTPException, ImportError):
            if not hybrid():
                raise
            return {
                "mode": "unavailable",
                "blocked": False,
                "answer": "Documentation métier indisponible. Les mesures restent consultables.",
            }

    if plan.kind == "greeting":
        return {
            "answer": (
                "Bonjour ! Posez-moi une question sur les mesures, les scores "
                "de risque ou les événements du parc simulé."
            ),
            "blocked": False,
            "mode": "analytics",
        }

    if plan.kind == "clarification":
        answer = "Pouvez-vous préciser l’indicateur, la machine ou la période ?"
        if not hybrid() and re.search(r"\btaux\b", q) and re.search(r"panne|defaillance", q):
            answer = (
                "Voulez-vous la part des machines en panne au dernier relevé "
                "ou la part ayant connu au moins une panne pendant la session ?"
            )
        return {"answer": answer, "blocked": False, "mode": plan.kind}

    if plan.kind == "unsupported":
        return {
            "answer": (
                "Information indisponible ou action non autorisée. "
                "Je peux seulement consulter les mesures, prédictions et événements simulés "
                "et la documentation métier."
            ),
            "blocked": True,
            "mode": plan.kind,
        }

    if not plan.sql:
        if hybrid():
            return {
                "mode": "clarification",
                "blocked": False,
                "answer": "Précisez la mesure et la période, par exemple « Vitesse maximale de M3 hier ».",
            }
        raise HTTPException(502, "La consultation proposée est incomplète.")

    try:
        result = query_data(plan.sql)
    except (sqlite3.DatabaseError, ValueError) as exc:
        if hybrid():
            _cached_plan.cache_clear()
            return {
                "mode": "clarification",
                "blocked": False,
                "answer": "Calcul non validé. Pouvez-vous préciser une mesure et une période ?",
            }
        raise HTTPException(
            422,
            "La consultation proposée n'a pas pu être validée ou exécutée. "
            "Veuillez reformuler la question.",
        ) from exc

    return {
        "answer": format_result(result),
        "blocked": False,
        "mode": "analytics",
        "latency_s": round(time.perf_counter() - started, 2),
        "evidence": result,
        "query": plan.sql,
    }
