"""Assistant métier : interprétation contrôlée et réponses issues des données."""

import json
import os
import re
from typing import Literal
from urllib.request import Request, urlopen

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/maintenance", tags=["Assistant métier"])


class Question(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    selected_machine: str | None = Field(default=None, pattern=r"^M\d{3}$")


class Plan(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["fleet_summary", "risk_ranking", "machine_details", "greeting", "unsupported"]
    machine_id: str | None = Field(default=None, pattern=r"^M\d{3}$")
    limit: int = Field(default=5, ge=1, le=10)


SYSTEM = """
Tu interprètes une question pour un assistant de maintenance prédictive.
Réponds uniquement en JSON conforme au schéma fourni.
Choisis UNE action :
- fleet_summary : résumé global de l'état actuel du parc simulé.
- risk_ranking : classement actuel des scores de panne les plus élevés.
  limit est le nombre demandé, entre 1 et 10, sinon 5.
- machine_details : état actuel et dernières mesures d'UNE machine.
  machine_id doit provenir de la question ou de la sélection fournie.
- greeting : simple salutation ou présentation.
- unsupported : toute autre demande.

IMPORTANT :
Les listes filtrées (seulement les machines en panne ou en maintenance),
les comparaisons entre machines, les évolutions historiques, les causes,
les explications SHAP, les conseils d'intervention et les actions sur les
machines ne sont PAS encore disponibles : choisis unsupported.
Une demande passée, future ou contenant plusieurs questions différentes
doit également être unsupported.
N'invente jamais d'identifiant et ne produis aucun SQL ou code.
Les champs attendus sont action, machine_id, limit.
"""


def interpret_with_llm(question, selected_machine=None):
    base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/")
    payload = {
        "model": os.getenv("LLM_MODEL", "qwen3.5:4b"),
        "messages": [
            {"role": "system", "content": SYSTEM},
            {
                "role": "user",
                "content": json.dumps(
                    {
                        "question": question,
                        "selected_machine": selected_machine,
                    },
                    ensure_ascii=False,
                ),
            },
        ],
        "stream": False,
        "think": False,
        "format": Plan.model_json_schema(),
        "options": {"temperature": 0, "num_predict": 192},
    }
    request = Request(
        f"{base_url}/api/chat",
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=90) as response:
            result = json.load(response)
        plan = Plan.model_validate_json(result["message"]["content"])
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise HTTPException(
            503, "L'interprétation de la question est indisponible. Réessayez."
        ) from exc

    explicit_ids = set(re.findall(r"\bM\d{3}\b", question.upper()))
    if len(explicit_ids) > 1:
        return Plan(action="unsupported")
    if plan.action == "machine_details":
        expected = next(iter(explicit_ids), selected_machine)
        if not expected:
            return Plan(action="unsupported")
        plan.machine_id = expected
    return plan


@router.post("/ask")
def ask_maintenance(body: Question):
    from analytics_assistant import answer_question

    return answer_question(body.question, body.selected_machine)


def interpret_common_question(question, selected_machine=None):
    """Reconnaît les consultations simples sans appeler le LLM."""
    from guardrails import normalize

    q = normalize(question).strip()
    q = re.sub(r"\s+", " ", q)

    # Ces demandes nécessitent des fonctions qui ne sont pas encore raccordées.
    unavailable = (
        r"\b(pourquoi|cause|causes|shap|reparer|arreter|redemarrer)\b"
        r"|\b(hier|demain|historique|evolution|evolue|evoluee)\b"
        r"|depuis|semaine|derniere heure|compare|comparaison"
    )
    if re.search(unavailable, q):
        return Plan(action="unsupported")

    if re.fullmatch(r"(bonjour|salut|bonsoir|hello|merci)[ !?.]*", q):
        return Plan(action="greeting")

    ids = {f"M{int(number):03d}" for number in re.findall(r"\bm\s*(\d{1,3})\b", q)}
    if len(ids) > 1:
        return Plan(action="unsupported")

    detail_words = r"etat|fiche|mesure|temperature|couple|usure|vitesse|score|risque"
    if ids and (re.search(detail_words, q) or re.fullmatch(r"m\s*\d{1,3}[ ?.]*", q)):
        return Plan(action="machine_details", machine_id=next(iter(ids)))

    if (
        selected_machine
        and re.search(r"cette machine|machine selectionnee", q)
        and re.search(detail_words, q)
    ):
        return Plan(action="machine_details", machine_id=selected_machine)

    ranking = (
        re.search(r"risque|score", q)
        and re.search(r"plus|eleve|fort|haut|classement|top", q)
        and re.search(r"machine|parc", q)
    )
    if ranking:
        number = re.search(r"\b(\d+)\b", q)
        words = {
            "une": 1,
            "un": 1,
            "deux": 2,
            "trois": 3,
            "quatre": 4,
            "cinq": 5,
            "six": 6,
            "sept": 7,
            "huit": 8,
            "neuf": 9,
            "dix": 10,
        }
        limit = (
            int(number.group(1))
            if number
            else next(
                (value for word, value in words.items() if re.search(rf"\b{word}\b", q)),
                5,
            )
        )
        if not 1 <= limit <= 10:
            return Plan(action="unsupported")
        return Plan(action="risk_ranking", limit=limit)

    if re.search(r"resume|resumer|synthese|vue d.ensemble|situation", q) and re.search(
        r"parc|machines|global|generale", q
    ):
        return Plan(action="fleet_summary")

    return None


def interpret(question, selected_machine=None):
    common = interpret_common_question(question, selected_machine)
    if common is not None:
        return common
    return interpret_with_llm(question, selected_machine)
