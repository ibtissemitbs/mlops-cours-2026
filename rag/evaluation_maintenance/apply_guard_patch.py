"""Renforce l'autorisation SQLite sans modifier les données du simulateur."""

import ast
from datetime import datetime
from pathlib import Path


def replace_once(text, old, new):
    if text.count(old) != 1:
        raise SystemExit(f"Structure inattendue : {old!r}. Fichier non modifié.")
    return text.replace(old, new, 1)


def main():
    path = Path(__file__).resolve().parents[1] / "maintenance_analytics.py"
    text = path.read_text(encoding="utf-8")
    if "# Trusted view sources are generated per query." in text:
        print("Protection déjà appliquée.")
        return
    text = replace_once(text, "import re\n", "import re\nimport secrets\n")
    tree = ast.parse(text)
    functions = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "authorize"]
    if len(functions) != 1:
        raise SystemExit("Fonction authorize introuvable ou ambiguë.")
    function = functions[0]
    replacement = """def authorize(action, first, second, database, source, private_views=()):
    # Trusted view sources are generated per query.
    if action == sqlite3.SQLITE_SELECT:
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ:
        if database == "temp" and first in VIEWS | set(private_views):
            return sqlite3.SQLITE_OK
        if (
            database == "main"
            and first in {"measurements", "predictions", "events"}
            and source in private_views
        ):
            return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and (second or "").lower() in FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY
"""
    lines = text.splitlines(keepends=True)
    text = (
        "".join(lines[: function.lineno - 1]) + replacement + "".join(lines[function.end_lineno :])
    )
    text = replace_once(
        text,
        '        run_id = run["run_id"].replace("\'", "\'\'")',
        """        private_readings = "trusted_readings_" + secrets.token_hex(16)
        private_incidents = "trusted_incidents_" + secrets.token_hex(16)
        run_id = run["run_id"].replace("'", "''")""",
    )
    text = replace_once(
        text, "CREATE TEMP VIEW readings AS", 'CREATE TEMP VIEW "{private_readings}" AS'
    )
    text = replace_once(
        text, "CREATE TEMP VIEW incidents AS", 'CREATE TEMP VIEW "{private_incidents}" AS'
    )
    text = replace_once(
        text,
        "            WHERE run_id = '{run_id}';",
        """            WHERE run_id = '{run_id}';
            CREATE TEMP VIEW readings AS SELECT * FROM "{private_readings}";
            CREATE TEMP VIEW incidents AS SELECT * FROM "{private_incidents}";""",
    )
    text = replace_once(
        text,
        "        connection.set_authorizer(authorize)",
        """        connection.set_authorizer(
            lambda action, first, second, database, source: authorize(
                action, first, second, database, source,
                private_views=(private_readings, private_incidents),
            )
        )""",
    )
    ast.parse(text)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup = Path.home() / ".cache/mlops-assistant-backups" / stamp / path.name
    backup.parent.mkdir(parents=True, exist_ok=True)
    backup.write_bytes(path.read_bytes())
    path.write_text(text, encoding="utf-8")
    print(f"Protection appliquée. Sauvegarde : {backup}")


if __name__ == "__main__":
    main()
