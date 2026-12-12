"""Website reachability validation and evidence-based verification status."""

from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin

import httpx
from fastapi import HTTPException

from services.email_verification import validate_lead_emails
from utils.url_utils import normalized_url


async def validate_website_reachability(url: str) -> dict[str, Any]:
    """Check whether a website is reachable and returns accessible HTML."""
    safe_url = normalized_url(url)
    timeout = httpx.Timeout(5.0, connect=4.0, read=5.0)
    headers = {"User-Agent": "LeadForgeValidationBot/1.0 (+public website validation)"}

    try:
        async with httpx.AsyncClient(
            timeout=timeout, headers=headers, follow_redirects=False
        ) as client:
            response = await client.get(safe_url)
            if response.is_redirect:
                location = response.headers.get("location")
                if not location:
                    return {
                        "status": "blocked_or_invalid",
                        "reason": "Redirect response was missing a target URL.",
                        "final_url": safe_url,
                    }
                redirect_target = urljoin(safe_url, location)
                try:
                    normalized_url(redirect_target)
                except HTTPException:
                    return {
                        "status": "blocked_or_invalid",
                        "reason": "Redirect target is not a safe public URL.",
                        "final_url": safe_url,
                    }
                response = await client.get(redirect_target)
                final_url = redirect_target
            else:
                final_url = safe_url

            if response.status_code >= 400:
                return {
                    "status": "http_error",
                    "reason": f"Website responded with HTTP {response.status_code}.",
                    "final_url": final_url,
                }
            content_type = (response.headers.get("content-type", "") or "").lower()
            if (
                "text/html" not in content_type
                and "application/xhtml+xml" not in content_type
            ):
                return {
                    "status": "blocked_or_invalid",
                    "reason": "The website does not expose HTML content for validation.",
                    "final_url": final_url,
                }
            if len(response.content) > 250_000:
                return {
                    "status": "blocked_or_invalid",
                    "reason": "The website response was larger than the validation size limit.",
                    "final_url": final_url,
                }
            return {
                "status": "reachable",
                "reason": "The website is reachable and returned an accessible HTML response.",
                "final_url": final_url,
            }
    except httpx.HTTPError:
        return {
            "status": "unreachable",
            "reason": "The website did not respond within the short validation timeout.",
            "final_url": safe_url,
        }
    except HTTPException:
        return {
            "status": "blocked_or_invalid",
            "reason": "The website URL is not allowed or is not a public URL.",
            "final_url": safe_url,
        }


def compute_verification_status(
    email_checks: list[dict[str, Any]],
    website_check: dict[str, Any],
    hunter_checks: list[dict[str, Any]] | None = None,
    email_count: int | None = None,
) -> tuple[str, list[str]]:
    """Derive a status from conclusive validation evidence, never point totals."""
    remarks: list[str] = []
    passed = failed = incomplete = 0

    website_status = website_check.get("status")
    if website_status == "reachable":
        passed += 1
        remarks.append("Website: Reachable.")
    elif website_status in {"http_error", "blocked_or_invalid", "unreachable"}:
        failed += 1
        remarks.append(
            f"Website: {website_check.get('reason') or 'Validation failed.'}"
        )
    else:
        incomplete += 1
        remarks.append("Website verification has not been performed.")

    if not email_checks:
        incomplete += 1
        remarks.append("No email addresses available for domain verification.")
    for item in email_checks:
        email = item.get("email") or item.get("domain") or "Email domain"
        status = item.get("status")
        reason = item.get("reason") or "Validation could not be completed."
        if status == "found":
            passed += 1
            remarks.append(f"{email}: MX records found.")
        elif status in {"no_mx_record", "domain_not_found"}:
            failed += 1
            fallback = (
                "No MX record was found for this domain."
                if status == "no_mx_record"
                else "The domain does not exist in DNS."
            )
            remarks.append(f"{email}: {item.get('reason') or fallback}")
        elif status == "not_checked" and "syntax is invalid" in reason.lower():
            failed += 1
            remarks.append(f"{email}: {reason}")
        elif status == "not_checked" and "duplicate domain" in reason.lower():
            # The domain's result is already represented by the first address.
            remarks.append(f"{email}: {reason}")
        else:
            incomplete += 1
            remarks.append(f"{email}: {reason}")

    hunter_checks = hunter_checks or []
    expected_hunter_checks = (
        email_count if email_count is not None else len(email_checks)
    )
    if not expected_hunter_checks:
        incomplete += 1
        remarks.append(
            "Individual email verification could not be performed because no email addresses were found."
        )
    elif len(hunter_checks) < expected_hunter_checks:
        incomplete += 1
        remarks.append(
            "Individual email verification is incomplete for one or more email addresses."
        )

    for item in hunter_checks:
        email = item.get("email") or "Email address"
        status = str(item.get("status") or "unknown").lower()
        reason = item.get("reason")
        score = item.get("score")
        score_note = (
            f" Hunter confidence: {score}/100."
            if isinstance(score, (int, float))
            else ""
        )
        if status == "valid":
            passed += 1
            remarks.append(f"{email}: Valid." + score_note)
        elif status == "invalid":
            failed += 1
            remarks.append(
                f"{email}: Invalid." + score_note + (f" {reason}" if reason else "")
            )
        elif status == "disposable":
            failed += 1
            remarks.append(
                f"{email}: Disposable address (not suitable for professional outreach)."
                + score_note
                + (f" {reason}" if reason else "")
            )
        elif status == "accept_all":
            incomplete += 1
            remarks.append(
                f"{email}: Accept-all domain: individual mailbox deliverability could not be confirmed."
                + score_note
            )
        elif status == "webmail":
            incomplete += 1
            remarks.append(
                f"{email}: Webmail address classification."
                + score_note
                + (f" {reason}" if reason else "")
            )
        else:
            incomplete += 1
            remarks.append(
                f"{email}: {reason or 'Individual verification is pending or unavailable.'}"
            )

    if failed:
        return "needs_attention", remarks
    if not passed:
        return "not_verified", remarks
    if incomplete:
        return "partially_verified", remarks
    return "verified", remarks


async def build_lead_validation(
    website_url: str,
    emails: list[str],
    hunter_checks: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Build a complete validation result for a lead."""
    website_check = (
        await validate_website_reachability(website_url)
        if website_url
        else {
            "status": "not_checked",
            "reason": "No website URL was available for validation.",
            "final_url": "",
        }
    )
    email_checks = validate_lead_emails(emails[:10])
    validation_status, validation_remarks = compute_verification_status(
        email_checks,
        website_check,
        hunter_checks,
        len(emails),
    )
    summary = "; ".join(validation_remarks) or "Validation has not been performed."

    return {
        "validation_summary": summary,
        "validation_status": validation_status,
        "validation_details": {
            "website": website_check,
            "emails": email_checks,
            "hunter": hunter_checks or [],
            "remarks": validation_remarks,
        },
        "validation_last_run_at": datetime.now(timezone.utc).isoformat(),
    }
