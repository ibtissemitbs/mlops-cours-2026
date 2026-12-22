"""Vérifie les formulations courantes et les limites du routage."""

from unittest.mock import patch

import pytest

from maintenance_assistant import interpret


@pytest.mark.parametrize(
    ("question", "action", "machine_id", "limit"),
    [
        ("Résume la situation du parc.", "fleet_summary", None, 5),
        (
            "Quelles sont les trois machines avec les scores de risque les plus élevés ?",
            "risk_ranking",
            None,
            3,
        ),
        ("Affiche le top 5 des machines par score.", "risk_ranking", None, 5),
        ("Quel est l’état de M009 ?", "machine_details", "M009", 5),
        ("Donne les mesures de M003.", "machine_details", "M003", 5),
        ("bonjour", "greeting", None, 5),
        ("Pourquoi M009 est-elle en panne ?", "unsupported", None, 5),
        ("Quel était l’état de M009 hier ?", "unsupported", None, 5),
        ("Compare M001 et M009.", "unsupported", None, 5),
    ],
)
def test_common_questions(question, action, machine_id, limit):
    with patch("maintenance_assistant.interpret_with_llm") as llm:
        plan = interpret(question)

    llm.assert_not_called()
    assert plan.action == action
    assert plan.machine_id == machine_id
    assert plan.limit == limit


def test_selected_machine():
    with patch("maintenance_assistant.interpret_with_llm") as llm:
        plan = interpret("Quel est le risque de cette machine ?", "M003")

    llm.assert_not_called()
    assert plan.action == "machine_details"
    assert plan.machine_id == "M003"
