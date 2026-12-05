# OpportunityOS

**An AI-Powered Business Development Operating System for Indian MSMEs.**

OpportunityOS unifies opportunity discovery, buyer research, deterministic tender qualification, evidence-backed proposal drafting, CRM lead tracking, and a self-contained native execution engine inside a single workspace — built with React + TypeScript on the frontend, FastAPI + SQLAlchemy 2.0 on the backend, and Supabase PostgreSQL for persistent multi-tenant storage.

---

## 1. What We Are Building

Growing B2B businesses and MSMEs do not lack capabilities — they lose deals because business development runs across disconnected spreadsheets, government portals, PDFs, email threads, and ad-hoc reminders.

**OpportunityOS operates as a coordinated AI Business Development Department** that takes an MSME from raw opportunity discovery all the way to qualified bids, customized proposals, and disciplined follow-ups while keeping humans in full control of commercial commitments.

---

## 2. The Problem We Solved

| Pain Point for Indian MSMEs | How OpportunityOS Solves It |
| --- | --- |
| **Scattered tenders & buyer opportunities** | **Dual Discovery Radar** runs separate **Procurement Radar** (tenders, RFPs, RFQs, grants) and **B2B Customer Radar** (target companies) pipelines tied directly to the saved business profile. |
| **Wasted effort on ineligible bids** | **Deterministic Eligibility Engine** parses mandatory certifications, years of experience, financial thresholds, and location constraints in Python before a team invests days drafting a bid. |
| **Slow manual company research** | **B2B Intelligence** enriches target accounts, evaluates product/industry fit, flags data gaps honestly, and converts qualified companies into CRM leads in one click. |
| **Blank-page proposal writing & AI hallucinations** | **Proposal Studio** generates 12-section structured drafts strictly from verified workspace facts, marking missing details as explicit human placeholders instead of inventing numbers or certifications. |
| **Missed deadlines & forgotten follow-ups** | **Native Autonomous Execution Engine** schedules deadline reminders, missing-document checks, follow-up tasks, and weekly BD reports automatically — without requiring n8n, Zapier, or Redis. |
| **Security & external-action risk** | **Approval Centre** blocks external submissions or customer messages behind SHA-256 payload-locked human sign-off, while all DB and provider secrets stay strictly server-side (never exposed in the browser). |

---

## 3. End-to-End Platform Flow

```mermaid
flowchart LR
  A["1. Business Profile & Capabilities"] --> B["2. Discovery Radar (Procurement & B2B)"]
  B --> C["3. Deterministic Qualification & Scoring"]
  C --> D["4. CRM Leads & Company Intelligence"]
  C --> E["5. Proposal Studio (12 Sections + Evidence)"]
  E --> F["6. Native Automation Engine & Approval Centre"]
  D --> F
  F --> G["7. Tasks, Calendar & BD Analytics"]
```

1. **Workspace Registration & Business Profile**: Founders or BD leads register (`/register`), create an isolated workspace stored in Supabase PostgreSQL, and record products, services, certifications, licenses, service regions, and years of experience.
2. **Dual Discovery Radar (`/app/discover`)**:
   - **Procurement Radar**: Searches public procurement sources via Olostep, retrieves original source pages, extracts structured tender fields (title, buyer, reference number, publication date, deadline, budget, scope, eligibility), deduplicates records, and stores source URLs + timestamps in `evidence_records`.
   - **B2B Customer Radar**: Searches and enriches buyer companies via Crustdata, computes suitability against the business's catalog, generates a Company Intelligence Report, and supports one-click lead conversion.
   - Supports consistent multi-filter search across both live and labelled sample datasets.
3. **Deterministic Qualification Engine (`/app/opportunities`)**:
   Scores opportunities transparently across five dimensions:
   ```text
   score = 0.35 · product relevance
         + 0.25 · location suitability
         + 0.20 · eligibility
         + 0.10 · certifications and capabilities
         + 0.10 · deadline feasibility
   ```
   - Any mandatory `not_matched` criterion (e.g., missing certification or experience shortfall) forces `eligibility = not_matched` and caps the score at **30**.
   - Any mandatory `needs_verification` criterion caps the score at **85** until verified.
4. **CRM & Buyer Intelligence (`/app/leads`, `/app/companies`)**: Tracks buyer interactions, follow-up dates, pipeline stages, CSV import/export, and conversion between companies, leads, and opportunities.
5. **Proposal Studio (`/app/proposals`)**: Builds and versions 12 structured sections (including Cover Page and Compliance Matrix), supports autosave + version diffs, uses optional server-side OpenAI or Google Gemini (with deterministic template fallback), enforces human approval, and exports printable briefs.
6. **Native Autonomous Execution Engine (`/app/automation`, `python -m app.worker`)**:
   - Database-backed `AutomationJob` queue (`FOR UPDATE SKIP LOCKED` on PostgreSQL), timezone-aware recurring `JobScheduler`, exponential-backoff `RetryManager`, expired-lease crash recovery, `ActionRegistry`, and **Approval Centre** (`ApprovalRequest`).
7. **Insights & Execution (`/app/dashboard`, `/app/tasks`, `/app/calendar`, `/app/analytics`)**: Live funnel conversion metrics, deadline horizon, audit trail, and workspace exports.

---

## 4. Business Impact & Target Adoption

### Business Impact for MSMEs
- **Faster Go / No-Go Bid Decisions**: Teams identify disqualifying tender clauses in seconds rather than hours of manual PDF reading, redirecting bid capacity toward high-fit opportunities.
- **Zero Missed Deadlines & Consistent Follow-Through**: Automated 10-day deadline windows, missing-document tasks, and weekday lead follow-up queues eliminate pipeline leakage.
- **Audit-Ready Proposals & Governance**: Every extracted tender fact links back to its source URL and retrieval timestamp, and no external submission occurs without recorded human approval.
- **Lower Operational Tooling Overhead**: Consolidates discovery, CRM, bid qualification, proposal drafting, task tracking, and background workflow execution into one platform without paying for separate automation SaaS tools.

### Target Users & Growth Potential
OpportunityOS is designed for a broad, underserved B2B segment:
- **Indian Manufacturing & Industrial MSMEs** bidding on GeM, PSU, state industrial corporation (MIDC/SIDC), and enterprise supply tenders.
- **IT Services, SaaS & System Integrators** responding to government RFPs and enterprise RFQs.
- **EPC, Construction, Engineering & Healthcare Suppliers** managing multi-certification compliance and recurring vendor empanelments.
- **B2B Consultants & Bid Agencies** managing multiple client businesses cleanly through multi-workspace isolation and role-based access (`owner`, `administrator`, `manager`, `member`).

By pairing an immediately usable workspace (labelled sample data + deterministic rules) with live discovery and native automation, OpportunityOS supports bottom-up adoption by solo founders and scales naturally to 5–50 seat BD teams.

---

## 5. Architecture & Security Model

| Layer | Technology & Role |
| --- | --- |
| **Frontend** | React 18, Vite, TypeScript, Tailwind CSS, TanStack Query, React Router, React Hook Form + Zod, Recharts |
| **Backend API** | FastAPI, Pydantic v2, SQLAlchemy 2.0, Psycopg 3 (`psycopg[binary]`), PyJWT, bcrypt, Alembic |
| **Worker Process** | Standalone Python worker (`python -m app.worker`) sharing the PostgreSQL database queue |
| **Database** | **Supabase PostgreSQL** (Session Pooler with SSL) in production; SQLite supported locally for development & tests |
| **Server-Side AI & Data Providers** | Optional server-side Olostep, Crustdata, OpenAI-compatible LLMs, Google Gemini (`generateContent`), Keploy |

### Security Guarantees
- **Zero Secrets in the Frontend**: No database credentials, server environment variables, or external provider API keys are exposed in the React UI or shipped to the browser. All database queries, discovery scrapes, company enrichments, and LLM calls run strictly on the backend.
- **Workspace Isolation & RBAC**: Every `/api/v1/*` business query scopes strictly by `business_id` after verifying `BusinessMember` membership and role (`require_min_role`).
- **Session Security**: Passwords use `bcrypt` hashing; JWT access/refresh tokens use HTTP-only cookies (`SameSite=None; Secure` in HTTPS production) with Bearer fallback for cross-origin SPA hosting.

---

## 6. Database Schema (29 Tables + Alembic)

Managed via SQLAlchemy 2.0 models (`backend/app/models/`) and versioned Alembic migrations (`backend/migrations/versions/`):
- **Identity & Workspaces**: `users`, `businesses`, `business_members`, `business_products`, `business_services`, `business_certifications`, `business_documents`
- **Discovery & Qualification**: `opportunities`, `opportunity_sources`, `opportunity_requirements`, `opportunity_matches`, `evidence_records`, `discovery_jobs`, `saved_searches`
- **CRM & Proposals**: `companies`, `leads`, `lead_interactions`, `proposals`, `proposal_versions`
- **Agents & Native Automation**: `agents`, `agent_runs`, `workflows`, `workflow_runs`, `automation_jobs`, `approval_requests`
- **Operations & Governance**: `tasks`, `notifications`, `integrations`, `audit_logs`

For fresh Supabase PostgreSQL initialization, either run `alembic upgrade head` in `backend/` or execute [backend/migrations/supabase_schema.sql](backend/migrations/supabase_schema.sql) in the Supabase SQL Editor.

---

## 7. Quick Start (Local Development)

**Prerequisites**: Node 18+, Python 3.11+.

### 1. Backend API
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Optional: set DATABASE_URL in backend/.env to your Supabase Session Pooler URI
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

### 2. Native Background Worker (Optional for queued/scheduled jobs)
```bash
cd backend
python -m app.worker
```

### 3. Frontend
```bash
cd frontend
npm install
npm run dev
```
Open http://localhost:3000 (Vite proxies `/api` to `127.0.0.1:8000`).

---

## 8. Environment Variables (`backend/.env`)

All runtime secrets live exclusively in `backend/.env` (ignored by Git):

| Variable | Purpose |
| --- | --- |
| `ENV` | `development` or `production` |
| `DATABASE_URL` | Supabase PostgreSQL Session Pooler URI (`postgresql+psycopg://...?sslmode=require`), or leave blank in dev for local SQLite |
| `SECRET_KEY`, `JWT_SECRET_KEY` | Distinct 32+ char random secrets in production |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | JWT session lifetimes (`60`, `14`) |
| `COOKIE_SECURE` | `true` behind HTTPS in production |
| `FRONTEND_URL` | Allowed CORS origin(s), e.g. `https://opportunuty-os.onrender.com` |
| `WORKER_POLL_INTERVAL` | Polling interval in seconds for `python -m app.worker` (default `5`) |
| `OLOSTEP_API_KEY` | Optional server-side live procurement discovery |
| `CRUSTDATA_API_KEY` | Optional server-side B2B company intelligence |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL` | Optional OpenAI-compatible LLM support |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_BASE_URL` | Optional Google Gemini native API support |

### Frontend Variable (`frontend/.env` / Render Static Site)
| Variable | Purpose |
| --- | --- |
| `VITE_API_BASE_URL` | Backend API URL in split-origin production (e.g. `https://<backend>.onrender.com/api/v1`); leave empty locally |

---

## 9. Deployment (Render + Supabase)

A ready-to-use Render Blueprint is included in [render.yaml](render.yaml):
1. **Supabase**: Run [backend/migrations/supabase_schema.sql](backend/migrations/supabase_schema.sql) (or `alembic upgrade head`) and copy the **Session Pooler** URI (`port 5432`, `?sslmode=require`).
2. **Backend Web Service**: Root Directory `backend`, Build `pip install -r requirements.txt`, Start `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`, Health Check `/api/health`.
3. **Frontend Static Site**: Root Directory `frontend`, Build `npm ci && npm run build`, Publish `dist`, Rewrite `/*` → `/index.html`, Env `VITE_API_BASE_URL=https://<backend>.onrender.com/api/v1`.

---

## 10. Tests

```bash
cd backend
python -m pytest tests -q
```
Covers authentication & workspace isolation, deterministic matching rules & overrides, search filters, Supabase PostgreSQL config/migrations/persistence, SQLite migration utility, native job queue/locking/retries/approvals, and mocked Olostep/Crustdata/OpenAI/Gemini providers.
