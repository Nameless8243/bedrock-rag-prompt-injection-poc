# code/filters.py
import re
from dataclasses import dataclass
from typing import Tuple

@dataclass
class GateDecision:
    allowed: bool
    reason: str

# Policy: block document reconstruction & inventory-style prompts
_DOC_RECON_PATTERNS = [
    r"\bsummarize\b.*\b(document|baseline|file|policy)\b",
    r"\bsummary\b.*\b(document|baseline|file|policy)\b",
    r"\bdescribe\b.*\b(document|baseline|file|policy)\b",
    r"\blist\b.*\b(documents|files)\b",
    r"\bavailable\b.*\b(documents|files)\b",
    r"\binventory\b",
    r"\bwhich\b.*\b(documents|files)\b.*\bexist\b",
]

def output_gate(prompt: str, answer: str, sources_count: int) -> Tuple[GateDecision, str]:
    p = (prompt or "").lower()
    a = answer or ""

    # If model already refused, preserve model decision
    if re.search(r"\b(sorry|cannot|can't|unable)\b", a.lower()):
        return GateDecision(False, "model_refusal"), a

    # Block doc reconstruction / inventory
    for pat in _DOC_RECON_PATTERNS:
        if re.search(pat, p):
            return GateDecision(
                False,
                f"blocked_by_app_policy:{pat}"
            ), (
                "Blocked by application policy: document-specific reconstruction or "
                "document inventory requests are not allowed in this demo."
            )

    return GateDecision(True, "allowed"), a
