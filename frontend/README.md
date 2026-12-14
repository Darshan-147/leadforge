# LeadForge frontend

This Next.js 15 application is the authenticated LeadForge workspace.

## Architecture

- `src/app/page.tsx` redirects signed-in users (with non-expired sessions) to `/dashboard` and others to `/login`.
- `src/app/login/page.tsx` and `src/app/signup/page.tsx` implement Supabase email/password and Google OAuth (`src/components/social-auth-buttons.tsx`, wrapped in `src/components/auth-shell.tsx`) flows, and handle session-expiration (`?reason=session_expired`) and OAuth failure (`?error=...`) notices. During signup, `POST /api/validate-email-domain` (`src/app/api/validate-email-domain/route.ts`) validates email syntax and checks DNS `MX`, `A`, or `AAAA` records before calling Supabase `signUp`.
- `src/app/auth/callback/route.ts` exchanges the Supabase OAuth `code` for a cookie-backed session and redirects to a sanitized same-origin `next` path (defaulting to `/dashboard`), or `/login?error=oauth_failed` on failure.
- `src/app/dashboard/page.tsx` protects the dashboard during server rendering and enforces the 24-hour session window.
- `src/middleware.ts` refreshes cookie-backed Supabase sessions and signs out/redirects sessions older than 24 hours.
- `src/lib/auth-session.ts` provides `SESSION_MAX_AGE_MS` (24 hours), `isSessionExpired`, `getRemainingSessionMs`, and `sanitizeNextPath` helpers.
- `src/components/dashboard.tsx` loads leads/stats (with animated loading indicators in stats cards), discovers companies, scans candidates or directly submitted URLs, filters leads (`search`, `status`, `min_score`), updates status, reruns validation, deletes leads, exports filter-scoped CSVs, displays completeness scores and expandable/hoverable score reasons, validation details, contact lists, and social links, and signs out.
- `src/components/lead-assistant.tsx` renders the floating/expandable Gemini AI assistant widget (`LeadAssistant`) with quick prompts, minimize/expand/reset controls, SSE streaming (`/api/chat/stream` including `discovery_results` that populate the dashboard's discovery candidates), and native Confirm/Cancel cards for write previews (`/api/chat/confirm`, `/api/chat/cancel`).
- `src/lib/supabase/` creates browser and server Supabase clients.

Dashboard and AI assistant requests send the active Supabase access token as `Authorization: Bearer <token>` and enforce the 24-hour session lifetime client-side as well. The API URL defaults to `http://127.0.0.1:8000` only when `NEXT_PUBLIC_API_BASE_URL` is unset.

## Setup

```powershell
npm install
Copy-Item .env.example .env
npm run dev
```

Set `NEXT_PUBLIC_API_BASE_URL`, `NEXT_PUBLIC_SUPABASE_URL`, and `NEXT_PUBLIC_SUPABASE_PUBLISHABLE_KEY` in `.env`. The backend must include this frontend origin in `FRONTEND_ORIGIN`.

For Google OAuth, enable the Google provider in Supabase (`Authentication → Providers → Google`), set **Site URL** to your primary app origin, and add `http://localhost:3000/**` (plus `https://<your-domain>/**` in production) to **Redirect URLs** so `/auth/callback?next=/dashboard` is permitted.

## Commands

```powershell
npm run dev            # development server
npm run lint           # ESLint
npm run test           # Vitest + React Testing Library
npm run test:watch     # watch mode
npm run test:coverage  # text and HTML coverage
npm run build          # production build and type validation
npm run start          # serve production build
```

Tests are colocated with routes, middleware, lib helpers, and components (`src/app/**/route.test.ts`, `src/app/**/page.test.tsx`, `src/middleware.test.ts`, `src/lib/auth-session.test.ts`, `src/components/*.test.tsx`) and mock Supabase plus HTTP responses, so they require no real account or external service.

## Current limitations

- The dashboard is a single client component with no pagination UI or server-side lead prefetching.
- The country picker exposes India, United States, United Kingdom, and Canada.
- Failures appear as toast messages; there is no dedicated offline/error page.

See the [root README](../README.md) for full setup and [the backend README](../backend/README.md) for API details.
