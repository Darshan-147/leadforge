"""Lead scoring heuristics."""

from typing import Any

TRUSTED_COMPANY_NAME_SOURCES = {
    "page_title",
    "og_site_name",
    "organization_schema",
}

COMPLETENESS_WEIGHTS = {
    "website": 15,
    "company_name": 20,
    "description": 15,
    "email": 25,
    "phone": 15,
    "social": 10,
}


def score_company_name(company_name: str | None, name_source: str | None) -> int:
    """Return bonus points for a company name from a trusted extraction source."""
    if not company_name or not company_name.strip():
        return 0
    if name_source not in TRUSTED_COMPANY_NAME_SOURCES:
        return 0
    return COMPLETENESS_WEIGHTS["company_name"]


def score_completeness(
    company_name: str | None,
    description: str | None,
    emails: list[str],
    phones: list[str],
    socials: dict[str, list[str]],
    name_source: str | None = None,
) -> tuple[int, list[str]]:
    """Compute a completeness score from the lead fields found on its website."""
    score = COMPLETENESS_WEIGHTS["website"]
    reasons = [f"Public website found (+{COMPLETENESS_WEIGHTS['website']})"]
    company_name_score = score_company_name(company_name, name_source)
    if company_name_score:
        score += company_name_score
        reasons.append(f"Company name identified (+{company_name_score})")
    if description:
        score += COMPLETENESS_WEIGHTS["description"]
        reasons.append(
            f"Company description found (+{COMPLETENESS_WEIGHTS['description']})"
        )
    if emails:
        score += COMPLETENESS_WEIGHTS["email"]
        reasons.append(f"Email contact signal found (+{COMPLETENESS_WEIGHTS['email']})")
    if phones:
        score += COMPLETENESS_WEIGHTS["phone"]
        reasons.append(f"Phone contact signal found (+{COMPLETENESS_WEIGHTS['phone']})")
    if socials:
        score += COMPLETENESS_WEIGHTS["social"]
        reasons.append(
            f"Social profile links found (+{COMPLETENESS_WEIGHTS['social']})"
        )
    return min(score, 100), reasons


def score_lead(*args: Any, **kwargs: Any) -> tuple[int, list[str]]:
    """Backward-compatible alias for the former lead-score calculation."""
    return score_completeness(*args, **kwargs)
