"""Scope of the reviewed public agreement. No account or network interrogation."""

REVIEWED = "2026-12-17"
TERMS = "https://fyers.in/terms-and-conditions-api"
RESTRICTION = (
    "FYERS exchange data is restricted for technical tools and paper trading "
    "under API terms section 11. No separate permission is verified."
)


def require_research_rights():
    # A login, a subscription tier or a saved file cannot establish purpose-specific rights.
    raise ValueError(RESTRICTION)
