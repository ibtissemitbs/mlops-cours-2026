"""Tests de la règle d'alerte pédagogique, sans API ni base de données."""

import pytest

from maintenance.check_drift import compare_windows


def readings():
    return [
        {
            "Air temperature [K]": 298.0,
            "Process temperature [K]": 308.0,
            "Rotational speed [rpm]": 1500.0,
            "Torque [Nm]": 45.0,
            "Tool wear [min]": 100.0,
        }
        for _ in range(12)
    ]


def compare(reference, current):
    return compare_windows(reference, current, alpha=0.05, psi_threshold=0.2)


def test_unchanged_measurements_do_not_alert():
    assert not any(row["demo_alert"] for row in compare(readings(), readings()))


def test_large_changes_alert_on_expected_sensors():
    current = readings()
    for row in current:
        row["Air temperature [K]"] += 3
        row["Process temperature [K]"] += 3
        row["Torque [Nm]"] += 20
        row["Tool wear [min]"] += 70

    alerted = {row["column"] for row in compare(readings(), current) if row["demo_alert"]}
    assert alerted == {
        "Air temperature [K]",
        "Process temperature [K]",
        "Torque [Nm]",
        "Tool wear [min]",
    }


def test_small_change_is_not_a_material_alert():
    current = readings()
    for row in current:
        row["Process temperature [K]"] += 0.1

    result = next(
        row for row in compare(readings(), current) if row["column"] == "Process temperature [K]"
    )
    assert result["statistical_signal"]
    assert not result["material_change"]
    assert not result["demo_alert"]


def test_insufficient_measurements_are_rejected():
    with pytest.raises(ValueError, match="12 mesures"):
        compare(readings()[:5], readings())
