# LeadForge — B2B Lead Generation & Research Platform

Discover, research, and export qualified B2B leads using automated web research.

## 🎥 Project Walkthrough

<a href="https://drive.google.com/file/d/1nu_Mw5onq_dFlYxjQJ2W4pT-yPCZ3mtu/view" target="_blank" rel="noopener noreferrer">
  <img
    src="https://github.com/user-attachments/assets/c81ea92d-822f-42c8-bc1a-ce2ef5ae0d12"
    alt="LeadForge video walkthrough"
    width="800"
    height="380"
  />
</a>

A short demonstration of LeadForge's core features, lead discovery workflow, and export functionality. Click on the image to watch the video. Link may or may not open in a new tab, right click and open it in a new tab if you want this tab open.

## Architecture

LeadForge is a full-stack lead generation and research application. It combines a Next.js + React.js frontend, a FastAPI backend, Supabase authentication and PostgreSQL storage, and Amazon S3 for private CSV exports.

### System Architecture

```mermaid
flowchart TB
    U["User / Browser"]

    subgraph Frontend["Frontend — Vercel"]
        FE["Next.js 15 · React 19 · TypeScript"]
        UI["Dashboard · Search · Lead Management · AI Assistant"]
        AUTH["Supabase SSR Authentication"]
        FE --> UI
        FE --> AUTH
    end

    subgraph Backend["Backend — Render"]
        API["FastAPI REST API"]
        AUTHZ["Bearer Token Verification"]
        DISC["Company Discovery — DDGS"]
        SCAN["Website Scanner — HTTPX + Beautiful Soup"]
        SCORE["Completeness Scoring and Validation"]
        AI["AI Assistant — Google Gemini"]
        LIMIT["Per-user API Rate Limiting"]
        EXPORT["CSV Export Service — boto3"]

        API --> AUTHZ
        API --> LIMIT
        API --> DISC
        API --> SCAN
        SCAN --> SCORE
        API --> AI
        API --> EXPORT
    end

    subgraph Supabase["Supabase"]
        SA["Supabase Auth"]
        DB[("PostgreSQL Database")]
        RLS["Row Level Security (RLS)"]
    end

    subgraph AWS["Amazon Web Services"]
        IAM["IAM Permissions"]
        S3[("Private S3 Bucket")]
        URL["Temporary Presigned Download URL"]
        IAM --> S3
        S3 --> URL
    end

    EXT["Public Websites"]
    SEARCH["DDGS Search Provider"]
    HUNTER["Hunter API (Optional)"]
    GEMINI["Google Gemini API (Optional)"]

    U --> FE
    AUTH <--> SA
    UI -->|"HTTPS + Bearer Token"| API
    AUTHZ --> SA
    DISC --> SEARCH
    SCAN --> EXT
    SCORE -. "Optional email verification" .-> HUNTER
    AI -. "Streaming chat + tool calls" .-> GEMINI
    AI -->|"User-scoped + confirmed writes"| RLS
    SCORE -->|"User-scoped database access"| RLS
    RLS --> DB
    EXPORT -->|"Fetch authenticated user's leads"| RLS
    EXPORT -->|"Upload CSV"| IAM
    URL -->|"Short-lived download link"| U
```

### Technology Stack

| Layer | Technologies | Responsibility |
|---|---|---|
| Frontend | Next.js 15, React 19, TypeScript, Tailwind CSS, Base UI | User interface, authentication flow, lead discovery, filtering, status management, deletion, statistics, AI assistant, and exports |
| Backend | Python, FastAPI, Uvicorn | REST API, authentication verification, discovery, website scanning, completeness scoring, validation, AI orchestration, and export processing |
| AI Assistant | Google Gemini (`google-genai`) | Streaming chat, product knowledge lookup, lead search/analysis, and confirmation-gated lead mutations |
| Web discovery | DDGS | Find candidate company websites from industry, location, keywords, and country |
| Website extraction | HTTPX, Beautiful Soup | Fetch public HTML pages and extract company information and contact signals |
| Email validation | `email-validator`, `dnspython`, optional Hunter API | Check email syntax, DNS MX records, and optional external verification signals |
| Authentication | Supabase Auth, Supabase SSR | Email/password and Google OAuth authentication and session management |
| Database | Supabase PostgreSQL, Row Level Security | Store and isolate user-owned lead records and associated metadata |
| Cloud object storage | Amazon S3 | Store generated CSV exports privately |
| Cloud permissions | AWS IAM | Restrict backend access to the required S3 resources |
| Frontend hosting | Vercel | Deploy and serve the Next.js application |
| Backend hosting | Render | Run the FastAPI application |

### Core Request Flows

#### 1. Authentication and authorization

1. Users register or sign in through Supabase Auth using email/password or Google OAuth (exchanging the PKCE code at `/auth/callback`). During signup, `POST /api/validate-email-domain` checks email syntax and verifies that the domain has DNS `MX`, `A`, or `AAAA` records before creating the account.
2. The frontend obtains the user's authenticated session and access token. Sessions are enforced with a 24-hour maximum lifetime from sign-in (`last_sign_in_at`) on both the frontend middleware/client and the backend.
3. The frontend sends API requests to FastAPI over HTTPS with a Bearer token.
4. The backend verifies the token against Supabase Auth (and checks the 24-hour session window) before allowing protected operations.
5. User-facing database queries use the authenticated user's token with the Supabase publishable key, allowing PostgreSQL Row Level Security policies to enforce data isolation.
6. The Supabase service-role key remains exclusively on the backend for privileged server-side operations.

#### 2. Lead discovery and website scanning

1. The user submits an industry, location, keywords, country (2-letter code, default `IN`), and desired result count (1–20, default 10)—or asks the AI assistant to discover businesses.
2. The backend queries DDGS (caching results in memory for 300 seconds with a 30-second backoff on provider failure) and returns candidate company websites, filtering duplicate domains and common social networks or directories.
3. The user reviews candidates and selects a website to scan (or submits a website URL directly).
4. FastAPI fetches accessible public HTML using HTTPX and Beautiful Soup (including internal contact/about links), detects anti-bot/Cloudflare challenge pages, and rejects private or non-public network URLs (SSRF protection).
5. The scanner extracts company names (prioritizing JSON-LD Organization schema, Open Graph `site_name`, page titles, and headings), descriptions, email addresses, phone-like strings, and social links.
6. LeadForge computes an explainable heuristic completeness score (0–100) based on the available company and contact signals.
7. Website reachability, email syntax, DNS MX records, and optional Hunter results determine the lead's validation status (`verified`, `partially_verified`, `needs_attention`, or `not_verified`).
8. The resulting lead is upserted in Supabase under `(user_id, domain)` for the authenticated user, preserving any existing pipeline status on rescan.

The scanner is deliberately bounded: it processes at most five pages per scan and applies an eight-second HTTP request timeout by default. It does not bypass CAPTCHAs, authentication, paywalls, or anti-bot controls.

#### 3. Lead management

The dashboard calls the protected FastAPI endpoints to retrieve and filter leads, update lead statuses, rerun validation, delete individual leads, and load statistics. The backend uses authenticated, user-scoped database access, while RLS protects records from cross-user access.

Supported lead statuses are `new`, `reviewed`, `qualified`, and `disqualified`.

#### 4. AI assistant (`Google Gemini`)

1. The dashboard embeds a floating/expandable AI assistant (`LeadAssistant`) that connects to `POST /api/chat/stream` (SSE) or `POST /api/chat` (requires both `GEMINI_API_KEY` and `GEMINI_MODEL` on the backend).
2. The backend orchestrates Google Gemini with allowlisted, Pydantic-validated tools for product knowledge (`get_product_knowledge`), live company discovery (`discover_companies`, which streams `discovery_results` to populate the dashboard's discovery candidates), lead search/inspection (`search_leads`, `get_lead`), and quality analysis (`analyze_lead_quality`).
3. Mutating actions (`prepare_create_lead`, `prepare_update_lead`, `prepare_delete_lead`, `prepare_bulk_delete_leads`) only generate a user-bound, single-use, TTL-enforced pending confirmation preview—no database writes occur until the user clicks **Confirm** (`POST /api/chat/confirm`) or **Cancel** (`POST /api/chat/cancel`) in the UI. When `prepare_create_lead` is given a `website_url` or `domain`, it automatically scans and validates the website before generating the preview.

<img src="docs/images/ai-assistant-demo.jpg" alt="LeadForge AI assistant in the dashboard" width="600" />

*LeadForge AI assistant embedded in the dashboard, demonstrating real-time product guidance and AI agent integration.*

#### 5. AWS S3 CSV export

The CSV export workflow connects LeadForge to AWS without making the S3 bucket public.

1. The user clicks **Export CSV** in the frontend.
2. The frontend requests `GET /api/exports/leads` with the authenticated Supabase access token and the active `search`, `status`, and `min_score` filters.
3. FastAPI verifies the user and retrieves up to 500 matching leads through the RLS-protected database client.
4. The backend generates a UTF-8 CSV (with BOM for Excel compatibility) and uploads it to the private S3 bucket under a user-specific object prefix:

   `exports/{user_id}/{uuid}.csv`

5. The backend uses AWS credentials configured as Render environment variables and IAM permissions restricted to the required S3 objects.
6. S3 stores the generated file with server-side encryption using AES-256.
7. FastAPI returns a presigned download URL that expires after five minutes.
8. The browser downloads the file using that temporary URL. The bucket remains private.

The application does not need public S3 object access to provide downloads.

### API Overview

| Method | Endpoint | Purpose |
|---|---|---|
| `GET` | `/health` | Backend health check |
| `POST` | `/api/discover` | Discover candidate company websites |
| `POST` | `/api/scan` | Scan a website, score the lead, validate signals, and save the result |
| `GET` | `/api/leads` | Retrieve and filter the authenticated user's leads (`search`, `status`, `min_score`, `limit`) |
| `PATCH` | `/api/leads/{lead_id}/status` | Update a lead's pipeline status |
| `DELETE` | `/api/leads/{lead_id}` | Delete a user-owned lead |
| `POST` | `/api/leads/{lead_id}/validate` | Rerun lead validation |
| `GET` | `/api/stats` | Retrieve lead statistics |
| `GET` | `/api/exports/leads` | Generate and upload a filter-scoped CSV export to S3, then return a temporary download URL |
| `POST` | `/api/chat` | Run a synchronous AI assistant turn |
| `POST` | `/api/chat/stream` | Stream AI assistant deltas, tool statuses, discovery results, and confirmation previews over SSE |
| `POST` | `/api/chat/confirm` | Execute a pending AI write action after explicit user confirmation |
| `POST` | `/api/chat/cancel` | Cancel a pending AI write action without modifying records |

Protected endpoints require a valid Supabase access token. The `/health` endpoint is public.

### Security and Resource Controls

- **Authentication:** Supabase access tokens are verified server-side before protected API operations, with a 24-hour session lifetime enforced from sign-in.
- **Confirmation-gated AI writes:** AI-proposed create, update, delete, and bulk-delete actions require explicit user confirmation via single-use, user-bound, TTL-enforced action IDs before any database write executes.
- **Data isolation:** User-scoped database access and RLS policies restrict access to each user's records.
- **Secret management:** Privileged Supabase and AWS credentials are kept in backend environment variables and are not exposed through the frontend.
- **Private exports:** S3 Block Public Access is enabled; downloads use temporary presigned URLs.
- **Least privilege:** IAM permissions are restricted to the application's required S3 export objects.
- **Bounded scanning:** Website scans are restricted by page count and request timeout, and common private or non-public network destinations are rejected.
- **API rate limiting:** In-memory per-user limits are applied to protected endpoints to reduce repeated requests. These limits apply to a single backend process and reset when that process restarts; they are not a distributed rate-limiting system.
- **Cost awareness:** A monthly AWS budget alert is configured. A budget alert notifies the owner but does not automatically stop spending.

### Repository Structure

```text
leadforge/
├── frontend/
│   ├── src/
│   │   ├── app/
│   │   │   ├── api/
│   │   │   │   └── validate-email-domain/
│   │   │   │       └── route.ts
│   │   │   ├── auth/
│   │   │   │   └── callback/
│   │   │   │       ├── route.ts
│   │   │   │       └── route.test.ts
│   │   │   ├── dashboard/
│   │   │   │   └── page.tsx
│   │   │   ├── login/
│   │   │   │   ├── page.tsx
│   │   │   │   └── page.test.tsx
│   │   │   ├── signup/
│   │   │   │   ├── page.tsx
│   │   │   │   └── page.test.tsx
│   │   │   ├── globals.css
│   │   │   ├── layout.tsx
│   │   │   └── page.tsx
│   │   ├── components/
│   │   │   ├── ui/                  # Reusable UI components
│   │   │   ├── auth-shell.tsx
│   │   │   ├── dashboard.tsx
│   │   │   ├── dashboard.test.tsx
│   │   │   ├── lead-assistant.tsx
│   │   │   ├── lead-assistant.test.tsx
│   │   │   ├── social-auth-buttons.tsx
│   │   │   └── social-auth-buttons.test.tsx
│   │   ├── lib/
│   │   │   ├── supabase/
│   │   │   │   ├── client.ts
│   │   │   │   └── server.ts
│   │   │   ├── auth-session.ts
│   │   │   ├── auth-session.test.ts
│   │   │   └── utils.ts
│   │   ├── test/
│   │   │   └── setup.ts
│   │   ├── middleware.test.ts
│   │   └── middleware.ts
│   ├── .env.example
│   ├── components.json
│   ├── eslint.config.mjs
│   ├── package.json
│   ├── package-lock.json
│   ├── postcss.config.mjs
│   ├── next.config.ts
│   ├── tsconfig.json
│   ├── vitest.config.ts
│   └── README.md
│
├── backend/
│   ├── api/
│   │   ├── routers/
│   │   │   ├── chat.py
│   │   │   ├── discovery.py
│   │   │   ├── exports.py
│   │   │   ├── health.py
│   │   │   ├── leads.py
│   │   │   ├── scans.py
│   │   │   ├── stats.py
│   │   │   └── validation.py
│   │   └── index.py                # Vercel adapter entry point
│   ├── core/
│   │   ├── config.py               # Settings and logging
│   │   ├── rate_limiter.py         # Request rate limiting
│   │   └── security.py             # Authentication and authorization
│   ├── models/
│   │   └── requests.py              # Request schemas
│   ├── repositories/
│   │   ├── email_cache_repository.py
│   │   └── lead_repository.py
│   ├── services/
│   │   ├── ai_confirmations.py
│   │   ├── ai_knowledge.py
│   │   ├── ai_orchestrator.py
│   │   ├── ai_tools.py
│   │   ├── discovery_service.py
│   │   ├── email_verification.py
│   │   ├── export_service.py
│   │   ├── lead_scoring.py
│   │   ├── lead_validation.py
│   │   └── scanning_service.py
│   ├── tests/
│   │   ├── test_ai_assistant.py
│   │   ├── test_ai_tools_coverage.py
│   │   ├── test_application_structure.py
│   │   ├── test_company_name.py
│   │   ├── test_core_behaviors.py
│   │   ├── test_discovery_and_export.py
│   │   ├── test_lead_actions_and_export.py
│   │   ├── test_routers_and_repositories.py
│   │   └── test_session_expiration.py
│   ├── utils/
│   │   └── url_utils.py             # URL safety and normalization
│   ├── main.py                      # FastAPI application entry point
│   ├── requirements.txt
│   ├── requirements-dev.txt
│   ├── .env.example
│   ├── .coveragerc
│   ├── vercel.json
│   └── README.md
│
├── database/
│   ├── schema.sql
│   ├── migrations/
│   │   ├── 001_verification_status.sql
│   │   ├── 002_lead_validation.sql
│   │   ├── 003_hunter_email_verification.sql
│   │   ├── 004_completeness_score.sql
│   │   └── 005_add_lead_ownership.sql
│   └── README.md
│
├── .gitignore
└── README.md
```

The backend follows a modular architecture: API routers handle HTTP requests, services implement business workflows, repositories isolate database operations, and core modules manage configuration, security, and rate limiting. Shared URL-processing helpers live in `utils/`.

The frontend separates Next.js routes, reusable UI components, Supabase clients, and test setup into dedicated directories.

The database/ directory contains the base PostgreSQL schema, incremental migrations, and database documentation.

### Deployment Architecture

- **Vercel:** Deploys the `frontend` directory and supplies the public API URL and public Supabase configuration through environment variables.
- **Render:** Deploys the `backend` directory and supplies Supabase credentials, the allowed frontend origin, and AWS S3 configuration through environment variables.
- **Supabase:** Provides authentication (email/password and Google OAuth), PostgreSQL storage, and RLS-based data access. For Google OAuth, configure the Google provider in Supabase (`https://<project-ref>.supabase.co/auth/v1/callback` in Google Cloud Console), set Supabase **Site URL** to your primary frontend origin, and add `https://<domain>/**` (and `http://localhost:3000/**` for local dev) under **Redirect URLs**.
- **Amazon S3:** Stores private CSV exports in the configured AWS region, `ap-south-1`.

The frontend and backend communicate through the deployed HTTPS API. The backend connects separately to Supabase and Amazon S3 as needed.

### Current Scope and Limitations

LeadForge currently implements synchronous lead discovery and scanning, authenticated lead management (including deletion), validation, statistics, an optional Gemini-powered AI assistant with confirmation-gated writes, and private S3-backed filter-scoped CSV exports. Scanning is intentionally bounded, and concurrent scan scheduling, background job queues, distributed rate limiting/confirmation storage, automatic retries, and team-based access controls are not implemented. Website search results, contact extraction, and email verification can be incomplete or affected by external provider limits.
