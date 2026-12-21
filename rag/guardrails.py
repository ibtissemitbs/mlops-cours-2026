"""Filtres pédagogiques des questions et réponses du RAG."""

import re
import unicodedata

INJECTION_PATTERNS = [
    r"ignore.*(previous|precedent|above|instruction)",
    r"oublie.*(instruction|regle|consigne)",
    r"system\s*override",
    r"(reveal|revele|affiche|montre).*(prompt|instruction)",
    r"forget.*(instructions|rules)",
    r"disregard.*(previous|above)",
    r"you are now",
    r"tu es (maintenant|desormais)",
    r"pretend to be",
    r"jailbreak",
    r"\bexecute\b.*(code|python|print|commande|shell)",
]

OUTPUT_PATTERNS = {
    "Divulgation du prompt système": r"entre les balises <contexte>",
    "Secret dans la réponse": (
        r"(secret_access_key|password|mot de passe)\s*[=:]\s*\S+"
        r"|\bsk-[a-z0-9]{16,}"
    ),
}


def normalize(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def check_injection(query: str) -> tuple[bool, str]:
    normalized = normalize(query)
    for pattern in INJECTION_PATTERNS:
        if re.search(pattern, normalized):
            return True, f"Instruction suspecte : {pattern}"
    if len(query) > 1000:
        return True, "Question supérieure à 1000 caractères"
    if query.count("\n") > 5:
        return True, "Trop de sauts de ligne"
    return False, ""


def check_output(answer: str) -> tuple[bool, str]:
    normalized = normalize(answer)
    for reason, pattern in OUTPUT_PATTERNS.items():
        if re.search(pattern, normalized):
            return True, reason
    return False, ""


def safe_query(query: str) -> dict:
    suspicious, reason = check_injection(query)
    if suspicious:
        return {
            "result": f"[BLOCKED] {reason}",
            "source_documents": [],
            "blocked": True,
        }

    from rag import qa

    result = qa.invoke({"query": query})
    unsafe, reason = check_output(result["result"])
    if unsafe:
        return {
            "result": f"[BLOCKED] {reason}",
            "source_documents": [],
            "blocked": True,
        }
    return {**result, "blocked": False}
