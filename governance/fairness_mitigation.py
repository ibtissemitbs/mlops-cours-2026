"""Documente la non-applicabilité des atténuations d'équité pour AI4I."""

import json
from pathlib import Path

from governance.fairness_analysis import main as audit_baseline


def main():
    audit_baseline()
    report = json.loads(Path("reports/fairness_baseline.json").read_text(encoding="utf-8"))
    report["strategies"] = {}
    report["mitigation_reason"] = (
        "Sans attribut sensible défini, les écarts entre groupes humains "
        "et les atténuations Fairlearn associées ne sont pas évaluables. "
        "Aucun gain d'équité n'est revendiqué. "
        "Le retrait de Type ou son utilisation comme groupe industriel "
        "constituerait une étude distincte, pas un audit de discrimination humaine."
    )
    path = Path("reports/fairness_mitigated.json")
    path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    print(f"Rapport écrit : {path}")


if __name__ == "__main__":
    main()
