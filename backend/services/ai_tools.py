"""Allowlisted, Pydantic-validated AI tools and confirmation execution."""

import asyncio
import logging
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field, ValidationError

from core.security import AuthenticatedUser, get_db, get_user_db
from models.requests import DiscoverRequest
from repositories.lead_repository import (
    delete_lead,
    existing_lead_status,
    get_lead,
    list_leads,
    require_owned_lead,
    update_lead_fields,
    upsert_lead,
)
from services.ai_confirmations import (
    PendingConfirmation,
    cancel_pending_confirmation,
    consume_pending_confirmation,
    create_pending_confirmation,
)
from services.ai_knowledge import get_product_knowledge
from services.discovery_service import discover_candidates
from services.email_verification import normalize_email_address, validate_email_syntax
from services.lead_scoring import score_completeness
from services.scanning_service import scan_website_to_lead_payload
from utils.url_utils import domain_of, normalized_url

logger = logging.getLogger("leadforge.ai_audit")

ALLOWED_LEAD_STATUSES = ("new", "reviewed", "qualified", "disqualified")


class ProductKnowledgeInput(BaseModel):
    topic: str = Field(
        default="all",
        max_length=64,
        description="Topic such as discovery, enrichment, scoring, validation, email_verification, storage, duplicates, incomplete_leads, exports, integrations, limitations, or all.",
    )


class SearchLeadsInput(BaseModel):
    search: str = Field(default="", max_length=150)
    status: Literal["all", "new", "reviewed", "qualified", "disqualified"] = "all"
    validation_status: Literal[
        "all",
        "verified",
        "partially_verified",
        "needs_attention",
        "not_verified",
    ] = "all"
    min_score: int = Field(default=0, ge=0, le=100)
    limit: int = Field(default=20, ge=1, le=50)
    offset: int = Field(default=0, ge=0, le=500)


class GetLeadInput(BaseModel):
    lead_id: str = Field(min_length=1, max_length=128)


class AnalyzeLeadQualityInput(BaseModel):
    lead_id: str = Field(min_length=1, max_length=128)


class DiscoverCompaniesInput(BaseModel):
    industry: str = Field(min_length=2, max_length=100)
    location: str = Field(default="", max_length=100)
    keywords: str = Field(default="", max_length=100)
    country: Literal["IN", "US", "GB", "CA"] = "IN"
    limit: int = Field(default=10, ge=1, le=20)


class PrepareCreateLeadInput(BaseModel):
    company_name: str | None = Field(default=None, max_length=300)
    website_url: str | None = Field(default=None, max_length=500)
    domain: str | None = Field(default=None, max_length=255)
    emails: list[str] = Field(default_factory=list, max_length=10)
    phones: list[str] = Field(default_factory=list, max_length=10)
    description: str | None = Field(default=None, max_length=1000)
    status: Literal["new", "reviewed", "qualified", "disqualified"] = "new"


class PrepareUpdateLeadInput(BaseModel):
    lead_id: str = Field(min_length=1, max_length=128)
    company_name: str | None = Field(default=None, max_length=300)
    website_url: str | None = Field(default=None, max_length=500)
    description: str | None = Field(default=None, max_length=1000)
    emails: list[str] | None = Field(default=None, max_length=10)
    phones: list[str] | None = Field(default=None, max_length=10)
    status: Literal["new", "reviewed", "qualified", "disqualified"] | None = None


class PrepareDeleteLeadInput(BaseModel):
    lead_id: str = Field(min_length=1, max_length=128)


class PrepareBulkDeleteLeadsInput(BaseModel):
    search: str = Field(default="", max_length=150)
    status: Literal["all", "new", "reviewed", "qualified", "disqualified"] = "all"
    validation_status: Literal[
        "all",
        "verified",
        "partially_verified",
        "needs_attention",
        "not_verified",
    ] = "all"
    min_score: int | None = Field(default=None, ge=0, le=100)
    max_count: int = Field(default=25, ge=1, le=50)


def summarize_lead(lead: dict[str, Any]) -> dict[str, Any]:
    """Return a bounded, safe projection of a lead for AI context."""
    return {
        "id": lead.get("id"),
        "company_name": lead.get("company_name"),
        "domain": lead.get("domain"),
        "website_url": lead.get("website_url"),
        "description": lead.get("description"),
        "emails": list(lead.get("emails") or [])[:10],
        "phones": list(lead.get("phones") or [])[:10],
        "social_links": lead.get("social_links") or {},
        "completeness_score": lead.get("completeness_score", 0),
        "completeness_reasons": list(lead.get("completeness_reasons") or []),
        "status": lead.get("status", "new"),
        "validation_status": lead.get("validation_status", "not_verified"),
        "validation_summary": lead.get("validation_summary"),
        "created_at": lead.get("created_at"),
        "updated_at": lead.get("updated_at"),
    }


def _validate_and_normalize_emails(raw_emails: list[str]) -> list[str]:
    """Validate email syntax using the existing email_verification helper."""
    cleaned: list[str] = []
    invalid: list[str] = []
    for raw in raw_emails:
        candidate = (raw or "").strip()
        if not candidate:
            continue
        normalized = normalize_email_address(candidate)
        if not normalized:
            syntax = validate_email_syntax(candidate)
            invalid.append(f"{candidate} ({syntax.get('reason', 'invalid syntax')})")
        elif normalized not in cleaned:
            cleaned.append(normalized)
    if invalid:
        raise ValueError("Invalid email format: " + "; ".join(invalid))
    return cleaned


def _normalize_phones(raw_phones: list[str]) -> list[str]:
    cleaned: list[str] = []
    for raw in raw_phones:
        phone = (raw or "").strip()
        if phone and phone not in cleaned:
            cleaned.append(phone[:50])
    return cleaned


def _matches_search_term(lead: dict[str, Any], term: str) -> bool:
    needle = term.strip().lower()
    if not needle:
        return True
    haystacks = [
        str(lead.get("company_name") or ""),
        str(lead.get("domain") or ""),
        str(lead.get("description") or ""),
        str(lead.get("website_url") or ""),
        " ".join(str(e) for e in (lead.get("emails") or [])),
        " ".join(str(p) for p in (lead.get("phones") or [])),
    ]
    return any(needle in h.lower() for h in haystacks)


def tool_search_leads(
    args: SearchLeadsInput,
    user: AuthenticatedUser,
) -> dict[str, Any]:
    """Search and filter only the authenticated user's leads."""
    db = get_user_db(user)
    leads = list_leads(
        db,
        search=args.search,
        lead_status=args.status,
        min_score=args.min_score,
        limit=args.limit,
        validation_status=args.validation_status,
        offset=args.offset,
    )
    # Also support searching by email/phone if DB ilike on company/domain/description found nothing.
    if not leads and args.search.strip():
        broader = list_leads(
            db,
            search="",
            lead_status=args.status,
            min_score=args.min_score,
            limit=200,
            validation_status=args.validation_status,
            offset=0,
        )
        matched = [lead for lead in broader if _matches_search_term(lead, args.search)]
        leads = matched[args.offset : args.offset + args.limit]

    return {
        "count": len(leads),
        "offset": args.offset,
        "limit": args.limit,
        "leads": [summarize_lead(lead) for lead in leads],
    }


def tool_get_lead(
    args: GetLeadInput,
    user: AuthenticatedUser,
) -> dict[str, Any]:
    """Retrieve one owned lead with ownership verification."""
    require_owned_lead(get_db(), args.lead_id, user.id)
    lead = get_lead(get_user_db(user), args.lead_id)
    return {"lead": summarize_lead(lead)}


def tool_analyze_lead_quality(
    args: AnalyzeLeadQualityInput,
    user: AuthenticatedUser,
) -> dict[str, Any]:
    """Inspect missing fields and validation status to recommend improvements."""
    require_owned_lead(get_db(), args.lead_id, user.id)
    lead = get_lead(get_user_db(user), args.lead_id)

    missing_fields: list[str] = []
    suggestions: list[str] = []

    if not lead.get("company_name"):
        missing_fields.append("company_name")
        suggestions.append(
            "Add a verified company name (+20 completeness points when from a trusted source)."
        )
    if not lead.get("description"):
        missing_fields.append("description")
        suggestions.append("Add a short company description (+15 completeness points).")
    if not lead.get("emails"):
        missing_fields.append("emails")
        suggestions.append(
            "Add a business email address (+25 completeness points) or re-scan the website."
        )
    if not lead.get("phones"):
        missing_fields.append("phones")
        suggestions.append("Add a phone number (+15 completeness points).")
    if not lead.get("social_links"):
        missing_fields.append("social_links")
        suggestions.append(
            "Scan the website to capture LinkedIn/social links (+10 completeness points)."
        )

    validation_status = lead.get("validation_status") or "not_verified"
    if validation_status in {"not_verified", "partially_verified"}:
        suggestions.append(
            "Run lead validation on the dashboard to check website reachability and email MX/Hunter status."
        )
    elif validation_status == "needs_attention":
        suggestions.append(
            "Review the validation remarks—website reachability, DNS MX, or email verification reported an issue."
        )

    return {
        "lead": summarize_lead(lead),
        "completeness_score": lead.get("completeness_score", 0),
        "validation_status": validation_status,
        "validation_summary": lead.get("validation_summary"),
        "missing_fields": missing_fields,
        "suggestions": suggestions,
    }


async def tool_discover_companies(
    args: DiscoverCompaniesInput,
) -> dict[str, Any]:
    """Discover public company website candidates using the same pipeline as manual search."""
    request = DiscoverRequest(
        industry=args.industry.strip(),
        location=args.location.strip(),
        keywords=args.keywords.strip(),
        country=args.country,
        limit=args.limit,
    )
    result = await discover_candidates(request)
    return {
        "count": result.get("count", 0),
        "query": result.get("query", ""),
        "candidates": result.get("candidates", []),
        "search_params": {
            "industry": request.industry,
            "location": request.location,
            "keywords": request.keywords,
            "country": request.country,
            "limit": request.limit,
        },
    }


def _merge_unique(primary: list[str], secondary: list[str], max_items: int) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for item in [*primary, *secondary]:
        if item and item not in seen:
            seen.add(item)
            merged.append(item)
            if len(merged) >= max_items:
                break
    return merged


async def tool_prepare_create_lead(
    args: PrepareCreateLeadInput,
    user: AuthenticatedUser,
) -> tuple[dict[str, Any], PendingConfirmation | None]:
    """Scan/validate website and preview creating a new lead; never mutates the DB."""
    emails = _validate_and_normalize_emails(args.emails)
    phones = _normalize_phones(args.phones)

    raw_url = (args.website_url or "").strip()
    raw_domain = (args.domain or "").strip().lower()

    if not raw_url and raw_domain:
        raw_url = f"https://{raw_domain}"
    elif not raw_url and emails:
        email_domain = emails[0].rsplit("@", 1)[1]
        raw_url = f"https://{email_domain}"

    if not raw_url:
        return (
            {
                "needs_more_info": True,
                "missing_fields": ["website_url"],
                "message": "A website URL or domain is required to create a lead in LeadForge. Please provide the company's website URL or domain.",
            },
            None,
        )

    safe_url = normalized_url(raw_url)
    domain = domain_of(safe_url)
    company_name = (args.company_name or "").strip() or None
    description = (args.description or "").strip() or None
    has_manual_fields = bool(company_name or description or emails or phones)

    scan_warning: str | None = None
    scanned_lead: dict[str, Any] | None = None
    scanned_name_source: str | None = None

    try:
        scan_result = await scan_website_to_lead_payload(
            request_url=safe_url,
            user_id=user.id,
            cache_db_factory=get_db,
        )
        scanned_lead = scan_result.get("lead") or {}
        scanned_name_source = scan_result.get("company_name_source")
    except HTTPException as exc:
        if not has_manual_fields:
            return (
                {
                    "error": str(exc.detail),
                    "needs_more_info": True,
                    "message": f"Could not scan {safe_url}: {exc.detail}",
                },
                None,
            )
        scan_warning = (
            f"Website scan could not complete ({exc.detail}). "
            "Preview uses only the details you provided."
        )

    user_db = get_user_db(user)
    existing_status = existing_lead_status(user_db, domain)

    if scanned_lead is not None:
        scanned_name = scanned_lead.get("company_name")
        final_company_name = scanned_name or company_name
        final_name_source = (
            scanned_name_source
            if scanned_name
            else ("page_title" if company_name else None)
        )
        final_description = scanned_lead.get("description") or description
        final_emails = _merge_unique(
            list(scanned_lead.get("emails") or []), emails, 30
        )
        final_phones = _merge_unique(
            list(scanned_lead.get("phones") or []), phones, 20
        )
        final_socials = dict(scanned_lead.get("social_links") or {})
        final_url = scanned_lead.get("website_url") or safe_url
        final_domain = scanned_lead.get("domain") or domain
        score, reasons = score_completeness(
            company_name=final_company_name,
            description=final_description,
            emails=final_emails,
            phones=final_phones,
            socials=final_socials,
            name_source=final_name_source,
        )
        lead_payload = {
            **scanned_lead,
            "user_id": user.id,
            "domain": final_domain,
            "website_url": final_url,
            "company_name": final_company_name,
            "description": final_description,
            "emails": final_emails,
            "phones": final_phones,
            "social_links": final_socials,
            "source_url": final_url,
            "completeness_score": score,
            "completeness_reasons": reasons,
            "status": existing_status or args.status,
        }
    else:
        final_socials = {}
        final_url = safe_url
        final_domain = domain
        final_company_name = company_name
        final_description = description
        final_emails = emails
        final_phones = phones
        score, reasons = score_completeness(
            company_name=final_company_name,
            description=final_description,
            emails=final_emails,
            phones=final_phones,
            socials=final_socials,
            name_source="page_title" if final_company_name else None,
        )
        lead_payload = {
            "user_id": user.id,
            "domain": final_domain,
            "website_url": final_url,
            "company_name": final_company_name,
            "description": final_description,
            "emails": final_emails,
            "phones": final_phones,
            "social_links": final_socials,
            "source_url": final_url,
            "completeness_score": score,
            "completeness_reasons": reasons,
            "status": existing_status or args.status,
        }

    preview = {
        "action": (
            "Create Lead"
            if not existing_status
            else "Update Existing Lead (Duplicate Domain)"
        ),
        "duplicate_detected": bool(existing_status),
        "existing_status": existing_status,
        "lead": {
            "company_name": lead_payload.get("company_name") or final_domain,
            "domain": final_domain,
            "website_url": final_url,
            "emails": final_emails,
            "phones": final_phones,
            "description": final_description,
            "social_links": final_socials,
            "status": lead_payload["status"],
            "completeness_score": score,
            "completeness_reasons": reasons,
            "validation_status": lead_payload.get("validation_status"),
        },
        "note": (
            f"A lead for domain '{final_domain}' already exists (status: {existing_status}). Confirming will update that record while preserving its status."
            if existing_status
            else "Confirming will create this lead in your LeadForge pipeline."
        ),
    }
    if scan_warning:
        preview["warning"] = scan_warning

    confirmation = create_pending_confirmation(
        user_id=user.id,
        operation="create_lead",
        payload=lead_payload,
        preview=preview,
        expected_state={"domain": final_domain, "existed": bool(existing_status)},
    )
    return (
        {
            "status": "confirmation_required",
            "confirmation": confirmation.to_public_dict(),
        },
        confirmation,
    )


def tool_prepare_update_lead(
    args: PrepareUpdateLeadInput,
    user: AuthenticatedUser,
) -> tuple[dict[str, Any], PendingConfirmation | None]:
    """Validate ownership and preview field updates; never mutates the DB."""
    require_owned_lead(get_db(), args.lead_id, user.id)
    user_db = get_user_db(user)
    current = get_lead(user_db, args.lead_id)

    updates: dict[str, Any] = {}
    changes: list[dict[str, Any]] = []

    if args.company_name is not None:
        new_name = args.company_name.strip() or None
        if new_name != current.get("company_name"):
            updates["company_name"] = new_name
            changes.append(
                {
                    "field": "company_name",
                    "from": current.get("company_name"),
                    "to": new_name,
                }
            )

    if args.website_url is not None:
        safe_url = normalized_url(args.website_url)
        new_domain = domain_of(safe_url)
        if safe_url != current.get("website_url"):
            updates["website_url"] = safe_url
            updates["domain"] = new_domain
            changes.append(
                {
                    "field": "website_url",
                    "from": current.get("website_url"),
                    "to": safe_url,
                }
            )

    if args.description is not None:
        new_desc = args.description.strip() or None
        if new_desc != current.get("description"):
            updates["description"] = new_desc
            changes.append(
                {
                    "field": "description",
                    "from": current.get("description"),
                    "to": new_desc,
                }
            )

    if args.emails is not None:
        new_emails = _validate_and_normalize_emails(args.emails)
        if new_emails != list(current.get("emails") or []):
            updates["emails"] = new_emails
            changes.append(
                {
                    "field": "emails",
                    "from": current.get("emails") or [],
                    "to": new_emails,
                }
            )

    if args.phones is not None:
        new_phones = _normalize_phones(args.phones)
        if new_phones != list(current.get("phones") or []):
            updates["phones"] = new_phones
            changes.append(
                {
                    "field": "phones",
                    "from": current.get("phones") or [],
                    "to": new_phones,
                }
            )

    if args.status is not None and args.status != current.get("status"):
        updates["status"] = args.status
        changes.append(
            {"field": "status", "from": current.get("status"), "to": args.status}
        )

    if not changes:
        return (
            {
                "status": "no_changes",
                "message": "No fields differ from the current lead record.",
                "lead": summarize_lead(current),
            },
            None,
        )

    merged_name = updates.get("company_name", current.get("company_name"))
    merged_desc = updates.get("description", current.get("description"))
    merged_emails = updates.get("emails", list(current.get("emails") or []))
    merged_phones = updates.get("phones", list(current.get("phones") or []))
    merged_socials = current.get("social_links") or {}
    new_score, new_reasons = score_completeness(
        company_name=merged_name,
        description=merged_desc,
        emails=merged_emails,
        phones=merged_phones,
        socials=merged_socials,
        name_source="page_title" if merged_name else None,
    )
    updates["completeness_score"] = new_score
    updates["completeness_reasons"] = new_reasons

    preview = {
        "action": "Update Lead",
        "lead_id": args.lead_id,
        "lead_label": current.get("company_name") or current.get("domain"),
        "domain": current.get("domain"),
        "changes": changes,
    }
    confirmation = create_pending_confirmation(
        user_id=user.id,
        operation="update_lead",
        payload={
            "lead_id": args.lead_id,
            "updates": updates,
            "changed_fields": [c["field"] for c in changes],
        },
        preview=preview,
        expected_state={
            "lead_id": args.lead_id,
            "updated_at": current.get("updated_at"),
        },
    )
    return (
        {
            "status": "confirmation_required",
            "confirmation": confirmation.to_public_dict(),
        },
        confirmation,
    )


def tool_prepare_delete_lead(
    args: PrepareDeleteLeadInput,
    user: AuthenticatedUser,
) -> tuple[dict[str, Any], PendingConfirmation]:
    """Validate ownership and preview deleting a single lead."""
    require_owned_lead(get_db(), args.lead_id, user.id)
    lead = get_lead(get_user_db(user), args.lead_id)
    preview = {
        "action": "Delete Lead (Permanent)",
        "lead_id": args.lead_id,
        "record": {
            "id": lead.get("id"),
            "company_name": lead.get("company_name") or lead.get("domain"),
            "domain": lead.get("domain"),
            "emails": list(lead.get("emails") or []),
            "status": lead.get("status"),
        },
        "warning": "This permanently deletes the lead from your database and cannot be undone.",
    }
    confirmation = create_pending_confirmation(
        user_id=user.id,
        operation="delete_lead",
        payload={"lead_id": args.lead_id},
        preview=preview,
        expected_state={"lead_id": args.lead_id, "updated_at": lead.get("updated_at")},
    )
    return (
        {
            "status": "confirmation_required",
            "confirmation": confirmation.to_public_dict(),
        },
        confirmation,
    )


def tool_prepare_bulk_delete_leads(
    args: PrepareBulkDeleteLeadsInput,
    user: AuthenticatedUser,
) -> tuple[dict[str, Any], PendingConfirmation | None]:
    """Require explicit filter criteria and preview exact leads to be deleted."""
    has_filter = bool(
        args.search.strip()
        or args.status != "all"
        or args.validation_status != "all"
        or args.min_score is not None
    )
    if not has_filter:
        return (
            {
                "needs_more_info": True,
                "message": "Bulk deletion requires explicit filter criteria (such as search text, pipeline status, validation status, or minimum score). I cannot delete all leads without specific criteria.",
            },
            None,
        )

    db = get_user_db(user)
    leads = list_leads(
        db,
        search=args.search,
        lead_status=args.status,
        min_score=args.min_score or 0,
        limit=args.max_count,
        validation_status=args.validation_status,
    )
    if not leads and args.search.strip():
        broader = list_leads(
            db,
            search="",
            lead_status=args.status,
            min_score=args.min_score or 0,
            limit=200,
            validation_status=args.validation_status,
        )
        leads = [lead for lead in broader if _matches_search_term(lead, args.search)][
            : args.max_count
        ]

    if not leads:
        return (
            {
                "count": 0,
                "message": "No leads matched the specified deletion criteria.",
            },
            None,
        )

    records = [
        {
            "id": lead.get("id"),
            "company_name": lead.get("company_name") or lead.get("domain"),
            "domain": lead.get("domain"),
            "emails": list(lead.get("emails") or [])[:3],
            "status": lead.get("status"),
        }
        for lead in leads
    ]
    preview = {
        "action": f"Bulk Delete {len(records)} Lead(s) (Permanent)",
        "count": len(records),
        "records": records,
        "filters": {
            "search": args.search,
            "status": args.status,
            "validation_status": args.validation_status,
            "min_score": args.min_score,
        },
        "warning": f"This will permanently delete {len(records)} lead record(s) and cannot be undone.",
    }
    confirmation = create_pending_confirmation(
        user_id=user.id,
        operation="bulk_delete_leads",
        payload={"lead_ids": [r["id"] for r in records], "filters": preview["filters"]},
        preview=preview,
        expected_state={
            "records": {
                r["id"]: lead.get("updated_at") for r, lead in zip(records, leads)
            },
        },
    )
    return (
        {
            "status": "confirmation_required",
            "confirmation": confirmation.to_public_dict(),
        },
        confirmation,
    )


async def async_dispatch_tool_call(
    tool_name: str,
    raw_args: dict[str, Any],
    user: AuthenticatedUser,
) -> tuple[dict[str, Any], PendingConfirmation | None]:
    """Validate tool name & Pydantic arguments, then execute read or prepare_* tool."""
    try:
        if tool_name == "get_product_knowledge":
            parsed = ProductKnowledgeInput.model_validate(raw_args)
            return get_product_knowledge(parsed.topic), None
        if tool_name == "discover_companies":
            parsed = DiscoverCompaniesInput.model_validate(raw_args)
            return await tool_discover_companies(parsed), None
        if tool_name == "search_leads":
            parsed = SearchLeadsInput.model_validate(raw_args)
            return tool_search_leads(parsed, user), None
        if tool_name == "get_lead":
            parsed = GetLeadInput.model_validate(raw_args)
            return tool_get_lead(parsed, user), None
        if tool_name == "analyze_lead_quality":
            parsed = AnalyzeLeadQualityInput.model_validate(raw_args)
            return tool_analyze_lead_quality(parsed, user), None
        if tool_name == "prepare_create_lead":
            parsed = PrepareCreateLeadInput.model_validate(raw_args)
            return await tool_prepare_create_lead(parsed, user)
        if tool_name == "prepare_update_lead":
            parsed = PrepareUpdateLeadInput.model_validate(raw_args)
            return tool_prepare_update_lead(parsed, user)
        if tool_name == "prepare_delete_lead":
            parsed = PrepareDeleteLeadInput.model_validate(raw_args)
            return tool_prepare_delete_lead(parsed, user)
        if tool_name == "prepare_bulk_delete_leads":
            parsed = PrepareBulkDeleteLeadsInput.model_validate(raw_args)
            return tool_prepare_bulk_delete_leads(parsed, user)
    except ValidationError as exc:
        return {
            "error": f"Invalid tool arguments: {exc.errors()[0].get('msg', 'validation failed')}"
        }, None
    except ValueError as exc:
        return {"error": str(exc)}, None
    except HTTPException as exc:
        return {"error": str(exc.detail)}, None

    return {"error": f"Tool '{tool_name}' is not allowlisted."}, None


def dispatch_tool_call(
    tool_name: str,
    raw_args: dict[str, Any],
    user: AuthenticatedUser,
) -> tuple[dict[str, Any], PendingConfirmation | None]:
    """Synchronous wrapper around async_dispatch_tool_call for sync callers and unit tests."""
    return asyncio.run(async_dispatch_tool_call(tool_name, raw_args, user))


def execute_confirmed_action(
    action_id: str,
    user: AuthenticatedUser,
) -> dict[str, Any]:
    """Execute a previously previewed write action after explicit user confirmation."""
    pending = consume_pending_confirmation(action_id, user.id)
    user_db = get_user_db(user)
    service_db = get_db()

    if pending.operation == "create_lead":
        domain = pending.expected_state.get("domain")
        existed = pending.expected_state.get("existed")
        current_status = existing_lead_status(user_db, str(domain))
        if bool(current_status) != bool(existed):
            # Record state changed between preview and confirmation -> regenerate preview
            new_payload = dict(pending.payload)
            if current_status:
                new_payload["status"] = current_status
            new_preview = dict(pending.preview)
            new_preview["duplicate_detected"] = bool(current_status)
            new_preview["existing_status"] = current_status
            refreshed = create_pending_confirmation(
                user_id=user.id,
                operation="create_lead",
                payload=new_payload,
                preview=new_preview,
                expected_state={"domain": domain, "existed": bool(current_status)},
            )
            return {
                "status": "preview_updated",
                "message": "The lead state changed since the preview. Please review the updated preview and confirm again.",
                "confirmation": refreshed.to_public_dict(),
            }

        saved = upsert_lead(user_db, pending.payload)
        logger.info(
            "ai_lead_mutation operation=create_lead user_id=%s lead_id=%s domain=%s",
            user.id,
            saved.get("id"),
            saved.get("domain"),
        )
        return {
            "status": "executed",
            "operation": "create_lead",
            "message": f"Lead '{saved.get('company_name') or saved.get('domain')}' saved successfully.",
            "lead": summarize_lead(saved),
            "mutated": True,
        }

    if pending.operation == "update_lead":
        lead_id = pending.payload["lead_id"]
        require_owned_lead(service_db, lead_id, user.id)
        current = get_lead(user_db, lead_id)
        if current.get("updated_at") != pending.expected_state.get("updated_at"):
            refreshed = create_pending_confirmation(
                user_id=user.id,
                operation="update_lead",
                payload=pending.payload,
                preview=pending.preview,
                expected_state={
                    "lead_id": lead_id,
                    "updated_at": current.get("updated_at"),
                },
            )
            return {
                "status": "preview_updated",
                "message": "This lead was modified after your preview was generated. Please confirm the updated preview.",
                "confirmation": refreshed.to_public_dict(),
            }

        updated = update_lead_fields(user_db, lead_id, pending.payload["updates"])
        changed_fields = pending.payload.get("changed_fields", [])
        logger.info(
            "ai_lead_mutation operation=update_lead user_id=%s lead_id=%s fields=%s",
            user.id,
            lead_id,
            ",".join(changed_fields),
        )
        return {
            "status": "executed",
            "operation": "update_lead",
            "changed_fields": changed_fields,
            "message": f"Updated {', '.join(changed_fields)} on '{updated.get('company_name') or updated.get('domain')}'.",
            "lead": summarize_lead(updated),
            "mutated": True,
        }

    if pending.operation == "delete_lead":
        lead_id = pending.payload["lead_id"]
        require_owned_lead(service_db, lead_id, user.id)
        current = get_lead(user_db, lead_id)
        if current.get("updated_at") != pending.expected_state.get("updated_at"):
            refreshed = create_pending_confirmation(
                user_id=user.id,
                operation="delete_lead",
                payload=pending.payload,
                preview=pending.preview,
                expected_state={
                    "lead_id": lead_id,
                    "updated_at": current.get("updated_at"),
                },
            )
            return {
                "status": "preview_updated",
                "message": "This lead changed after your preview was generated. Please review and confirm again.",
                "confirmation": refreshed.to_public_dict(),
            }

        delete_lead(user_db, lead_id)
        logger.info(
            "ai_lead_mutation operation=delete_lead user_id=%s lead_id=%s",
            user.id,
            lead_id,
        )
        return {
            "status": "executed",
            "operation": "delete_lead",
            "deleted_id": lead_id,
            "message": f"Lead '{current.get('company_name') or current.get('domain')}' was permanently deleted.",
            "mutated": True,
        }

    if pending.operation == "bulk_delete_leads":
        lead_ids: list[str] = list(pending.payload.get("lead_ids") or [])
        expected_records: dict[str, Any] = pending.expected_state.get("records") or {}
        deleted_ids: list[str] = []
        for lead_id in lead_ids:
            require_owned_lead(service_db, lead_id, user.id)
            current = get_lead(user_db, lead_id)
            if current.get("updated_at") != expected_records.get(lead_id):
                raise HTTPException(
                    status_code=409,
                    detail="One or more leads changed since the bulk delete preview. Please ask the assistant to prepare the bulk deletion again.",
                )
        for lead_id in lead_ids:
            delete_lead(user_db, lead_id)
            deleted_ids.append(lead_id)

        logger.info(
            "ai_lead_mutation operation=bulk_delete_leads user_id=%s count=%s",
            user.id,
            len(deleted_ids),
        )
        return {
            "status": "executed",
            "operation": "bulk_delete_leads",
            "deleted_ids": deleted_ids,
            "message": f"Permanently deleted {len(deleted_ids)} lead record(s).",
            "mutated": True,
        }

    raise HTTPException(status_code=400, detail="Unsupported confirmation operation.")


def cancel_action(action_id: str, user: AuthenticatedUser) -> dict[str, Any]:
    """Cancel a pending confirmation for the authenticated user."""
    cancelled = cancel_pending_confirmation(action_id, user.id)
    return {
        "status": "cancelled",
        "action_id": cancelled.action_id,
        "operation": cancelled.operation,
        "message": "Action cancelled. No changes were made to your leads.",
    }
