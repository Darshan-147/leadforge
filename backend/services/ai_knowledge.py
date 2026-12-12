"""Factual product knowledge grounded in the LeadForge codebase."""

from core.config import settings

KNOWLEDGE_TOPICS: dict[str, dict[str, str]] = {
    "discovery": {
        "title": "Lead Discovery",
        "summary": (
            "LeadForge discovers candidate company websites via POST /api/discover using the free "
            "DuckDuckGo Search provider (ddgs). It builds a query from your industry, optional location, "
            "and optional keywords (e.g. '<industry> companies official website <location> <keywords>'), "
            "filters by country region (<country>-en, default IN), and returns 1 to 20 normalized "
            "public website candidates (one URL per domain). Results are cached in memory for 300 seconds "
            "with a 30-second backoff if the search provider fails."
        ),
    },
    "enrichment": {
        "title": "Website Scanning & Enrichment",
        "summary": (
            f"When you scan or enrich a website via POST /api/scan, LeadForge fetches up to "
            f"{settings.max_pages_per_scan} public HTML pages on that same domain (starting from the "
            "submitted URL and following relevant internal links like contact/about pages). It uses "
            "BeautifulSoup to extract the company name (from JSON-LD Organization schema, Open Graph "
            "site_name, page title, or headings), meta description, email addresses, phone numbers, "
            "and social profile links. It also detects anti-bot/Cloudflare challenge pages and rejects "
            "private/non-public URLs (SSRF protection). LeadForge does not run automatic background "
            "enrichment; enrichment happens when you trigger a scan."
        ),
    },
    "scoring": {
        "title": "Lead Completeness Scoring (0–100)",
        "summary": (
            "Completeness score measures how much contact and business data was found on the lead's "
            "website, capped at 100 points: Public website found (+15), Company name from a trusted "
            "source like page_title, og_site_name, or organization_schema (+20), Company description "
            "(+15), Email contact signal (+25), Phone contact signal (+15), and Social profile links "
            "(+10). The score reflects data completeness only—it does not determine email deliverability "
            "or verification status."
        ),
    },
    "validation": {
        "title": "Validation Status & Evidence",
        "summary": (
            "Validation status is derived strictly from conclusive technical checks—never from "
            "completeness score. The four statuses are: 'verified' (website reachable, MX records found, "
            "and all emails verified valid), 'partially_verified' (some checks passed, but some checks "
            "like individual email verification or accept-all domains are incomplete), 'needs_attention' "
            "(at least one check failed, such as unreachable/HTTP error website, invalid syntax, missing "
            "MX record, non-existent domain, or invalid/disposable email), and 'not_verified' (no "
            "checks have passed yet). Website reachability checks for an accessible HTML response "
            "under 250 KB within a 5-second timeout."
        ),
    },
    "email_verification": {
        "title": "Email Verification",
        "summary": (
            "LeadForge validates emails in up to three layers: (1) Syntax check using email-validator, "
            "(2) DNS MX record lookup using dnspython (2-second timeout) to verify the domain can receive "
            "mail, and (3) Individual mailbox verification via Hunter.io (when HUNTER_API_KEY is "
            "configured on the backend). Hunter results are cached in Supabase's email_verification_cache "
            f"table for {settings.hunter_cache_ttl_hours} hours and capped per scan "
            f"(default limit: {settings.hunter_verify_limit_per_scan})."
        ),
    },
    "storage": {
        "title": "Lead Storage & Security",
        "summary": (
            "Leads are stored in Supabase PostgreSQL in the public.leads table. Row Level Security (RLS) "
            "policies enforce that authenticated users can only select, insert, update, and delete their "
            "own leads (auth.uid() = user_id). Sessions expire after 24 hours from sign-in."
        ),
    },
    "duplicates": {
        "title": "Duplicate Lead Handling",
        "summary": (
            "Each user can have at most one lead per normalized domain, enforced by a unique index on "
            "(user_id, domain). When a domain is scanned or saved again for the same user, LeadForge "
            "performs an upsert that updates the lead's extracted details while preserving its existing "
            "pipeline status (new, reviewed, qualified, or disqualified)."
        ),
    },
    "incomplete_leads": {
        "title": "Incomplete Leads",
        "summary": (
            "If a website is missing emails, phones, description, or a trusted company name, the lead "
            "is still saved with the fields that were found. Its completeness_score will be lower "
            "(e.g., 15 if only the website was found), completeness_reasons will list only the signals "
            "present, and validation_status will remain 'not_verified' or 'partially_verified' until "
            "missing contact signals are added or verified."
        ),
    },
    "exports": {
        "title": "CSV Exports & File Storage",
        "summary": (
            "GET /api/exports/leads exports up to 500 leads matching your active search, status, and "
            "minimum score filters into a UTF-8 CSV (with BOM for Excel). The file is uploaded to a "
            "private AWS S3 bucket under exports/<user_id>/<uuid>.csv with AES-256 server-side "
            "encryption, and LeadForge returns a temporary presigned download URL valid for 300 seconds "
            "(5 minutes). Exported files are not stored in Supabase or on the local server."
        ),
    },
    "integrations": {
        "title": "Integrations",
        "summary": (
            "LeadForge integrates with: (1) Supabase Auth & PostgreSQL (authentication, RLS, lead storage, "
            "Hunter cache), (2) DuckDuckGo Search via ddgs (public website discovery), (3) Hunter.io "
            "Email Verifier API (optional, requires HUNTER_API_KEY), (4) AWS S3 via boto3 (optional "
            "private CSV exports, requires AWS_S3_BUCKET), and (5) Google Gemini via google-genai "
            "(this AI assistant)."
        ),
    },
    "limitations": {
        "title": "Current Limitations",
        "summary": (
            "Key limitations of the current LeadForge implementation: (1) Leads are company/website-centric—"
            "the public.leads table does not have separate columns for individual contact names or job "
            "titles/designations; (2) Discovery is capped at 20 candidates per query and relies on free "
            "DuckDuckGo search; (3) CSV exports are capped at 500 rows and require AWS S3 configuration; "
            "(4) Individual email verification requires HUNTER_API_KEY and is capped per scan; "
            "(5) Rate limiting and AI pending-action confirmations are stored in single-process memory; "
            "(6) There is no automatic background re-scanning or scheduled verification."
        ),
    },
}


def get_product_knowledge(topic: str = "all") -> dict[str, object]:
    """Return verified LeadForge product knowledge for a topic or all topics."""
    normalized = (topic or "all").strip().lower().replace(" ", "_")
    aliases = {
        "discover": "discovery",
        "search": "discovery",
        "scan": "enrichment",
        "scanning": "enrichment",
        "score": "scoring",
        "completeness": "scoring",
        "validate": "validation",
        "status": "validation",
        "email": "email_verification",
        "emails": "email_verification",
        "hunter": "email_verification",
        "store": "storage",
        "database": "storage",
        "supabase": "storage",
        "duplicate": "duplicates",
        "incomplete": "incomplete_leads",
        "export": "exports",
        "csv": "exports",
        "s3": "exports",
        "integration": "integrations",
        "limitation": "limitations",
        "limits": "limitations",
    }
    resolved = aliases.get(normalized, normalized)
    if resolved in KNOWLEDGE_TOPICS:
        return {"topic": resolved, **KNOWLEDGE_TOPICS[resolved]}
    return {
        "topic": "all",
        "sections": [
            {"topic": key, **value} for key, value in KNOWLEDGE_TOPICS.items()
        ],
    }
