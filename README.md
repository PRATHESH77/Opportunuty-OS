# OpportunityOS

**An Autonomous AI Business Development Operating System for Indian MSMEs.**

OpportunityOS transforms business development from scattered portals, spreadsheets, PDFs, and manual follow-ups into one coordinated operating system. Built with **React 18 + TypeScript + Tailwind CSS** on the frontend, **FastAPI + SQLAlchemy 2.0 + Psycopg 3** on the backend, **Supabase PostgreSQL** for persistent multi-tenant storage, **Olostep** for live procurement discovery & scraping, **Crustdata** for B2B company intelligence, and a **Native Autonomous Execution Engine** for scheduling, retries, and human-approved actions.

---

## Table of Contents

1. [What OpportunityOS Is](#1-what-opportunityos-is)
2. [Problems Solved & Business Impact](#2-problems-solved--business-impact)
3. [End-to-End Platform Workflow](#3-end-to-end-platform-workflow)
4. [Deep Dive: How Olostep Powers Procurement Radar](#4-deep-dive-how-olostep-powers-procurement-radar)
5. [Deep Dive: How Crustdata Powers B2B Customer Radar](#5-deep-dive-how-crustdata-powers-b2b-customer-radar)
6. [Deterministic Eligibility & Weighted Scoring](#6-deterministic-eligibility--weighted-scoring)
7. [Proposal Studio & Evidence Discipline](#7-proposal-studio--evidence-discipline)
8. [Native Autonomous Execution Engine & Approval Centre](#8-native-autonomous-execution-engine--approval-centre)
9. [Target Market & Adoption Strategy](#9-target-market--adoption-strategy)
10. [System Architecture & Security Model](#10-system-architecture--security-model)
11. [Database Schema (29 Tables + Supabase PostgreSQL)](#11-database-schema-29-tables--supabase-postgresql)
12. [Local Development, Environment & Deployment](#12-local-development-environment--deployment)
13. [Automated Testing](#13-automated-testing)

---

## 1. What OpportunityOS Is

Most business development tools solve only a single isolated task — a tender alert inbox, a generic contact CRM, or an ungrounded AI chat window. Indian MSMEs still end up manually reading 40-page tender documents, checking certifications too late, researching corporate buyers across tabs, rewriting bids from scratch, and missing submission deadlines.

**OpportunityOS acts like a full Business Development Department inside one workspace:**
- Stores structured facts about what your business builds, sells, certifies, licenses, and serves.
- Discovers both **public procurement opportunities** (tenders, RFPs, RFQs, grants) and **B2B corporate buyer accounts** in separate, purpose-built pipelines.
- Enforces **deterministic eligibility rules** in Python so no AI model ever claims you qualify when a mandatory requirement is missing.
- Drafts **12-section evidence-backed proposals** that cite verified facts and explicitly flag gaps for human review.
- Automates **deadlines, follow-ups, missing-document tasks, and executive briefs** through a self-contained database-backed job queue and Approval Centre.

---

## 2. Problems Solved & Business Impact

| MSME Business Problem | Root Cause Today | How OpportunityOS Solves It | Business Impact |
| --- | --- | --- | --- |
| **Missed or scattered opportunities** | Tenders live across GeM, state portals, PSU websites, and PDF notices; B2B buyers require manual research. | Dual **Procurement Radar (Olostep)** and **B2B Customer Radar (Crustdata)** run structured searches directly from your saved business profile. | Expands qualified top-of-funnel reach without hiring dedicated research analysts. |
| **Wasted hours on ineligible tenders** | Teams discover a missing ISO certification, turnover threshold, or experience clause days into bid prep. | **Deterministic Qualification Engine** separates mandatory eligibility gates from weighted scoring before drafting begins. | Instant Go / No-Go triage redirects team bandwidth to winnable tenders. |
| **Manual buyer intelligence overhead** | Sales reps piece together company headcount, HQ, growth, and product fit manually across browser tabs. | **B2B Intelligence** enriches company records via Crustdata, builds a fit report against your catalog, and converts companies to CRM leads in 1 click. | Shortens account research from hours to seconds while logging data gaps honestly. |
| **AI hallucinations in proposals** | Generic LLMs invent past project numbers, fake certifications, or unverified compliance claims. | **Proposal Studio** builds 12-section bids exclusively from verified profile facts and inserts explicit placeholders for missing items. | Eliminates compliance risk while cutting first-draft bid creation time dramatically. |
| **Broken follow-through & external risk** | Deadlines live in personal calendars; external workflow tools like n8n require extra hosting and lack approval governance. | **Native Autonomous Execution Engine** + **Approval Centre** automate internal tasks/reminders and require SHA-256 payload-verified human sign-off for external commitments. | Zero missed deadlines, zero unapproved customer emails/submissions, zero external orchestrator cost. |

---

## 3. End-to-End Platform Workflow

```mermaid
flowchart TD
  U["1. Register & Business Profile (/register, /onboarding)"] --> P["Saved Catalog, Regions, Certifications, Experience & Documents"]
  P --> PR["2A. Procurement Radar (Olostep Search + Scrape)"]
  P --> BR["2B. B2B Customer Radar (Crustdata Search + Enrich)"]

  PR --> EX["3. Structured Extraction & Evidence Ledger (verified / extracted / needs_review / missing)"]
  EX --> Q["4. Deterministic Qualification Engine (Weighted Score + Mandatory Overrides)"]

  BR --> CI["Company Intelligence Report + Product Fit Score"]
  CI --> CRM["5. CRM Leads Pipeline & Interaction Log"]
  Q --> CRM

  Q --> PROP["6. Proposal Studio (12 Sections, Versioning, Diffs, Template / Gemini / OpenAI)"]
  PROP --> APP["7. Approval Centre (SHA-256 Payload Lock + Manager Sign-off)"]

  P --> ENG["8. Native Autonomous Execution Engine (python -m app.worker)"]
  ENG --> |"Scheduled Scans & Retries"| TSK["Tasks, Deadline Reminders, Notifications & Weekly BD Brief"]
  ENG --> |"External Commitments"| APP
```

1. **Workspace Setup (`/register` → `/app/dashboard` & `/onboarding`)**: Users register an isolated business workspace backed by Supabase PostgreSQL, provisioning 5 dedicated agents (`Discovery`, `Business Intelligence`, `Qualification`, `Proposal`, `Workflow`). Users record products, services, certifications, licenses, service regions, turnover/documents, and years of experience.
2. **Discovery (`/app/discover`)**: Teams choose either **Procurement** (tenders/RFPs/grants) or **B2B Buyers** (corporate prospects), filter across 13 parameters (consistent across live & sample datasets), and inspect real-time 7-stage progress.
3. **Qualification (`/app/opportunities`)**: Every opportunity receives a 0–100 score broken down across 5 transparent dimensions alongside mandatory requirement checks (`matched`, `needs_verification`, `not_matched`).
4. **CRM & Buyer Intelligence (`/app/companies`, `/app/leads`)**: Research buyer companies, review intelligence reports, import/export CSV leads, log calls/emails, and convert companies ↔ leads ↔ opportunities.
5. **Proposal Studio (`/app/proposals`)**: Generate, autosave, version-compare, approve, and export 12-section bids (`Cover Page`, `Executive Summary`, `Compliance Matrix`, etc.).
6. **Automation & Governance (`/app/automation`, `/app/tasks`, `/app/calendar`, `/app/analytics`)**: Schedule recurring pipelines, monitor background worker jobs, approve or reject sensitive actions, and track funnel conversion metrics.

---

## 4. Deep Dive: How Olostep Powers Procurement Radar

Procurement Radar is implemented in [olostep/client.py](backend/app/integrations/olostep/client.py), [discovery_service.py](backend/app/services/discovery_service.py), and [extraction_service.py](backend/app/services/extraction_service.py). It transforms raw web search into **verified, deduplicated, evidence-backed tender records** — never raw search snippets.

### Olostep API Endpoints & Transport
- **Client**: `OlostepClient` targeting `https://api.olostep.com/v1` with server-side `Authorization: Bearer <OLOSTEP_API_KEY>`, automatic retries on `HTTP 429` rate limits or timeouts, and explicit `OlostepError` reporting if disconnected or rejected (`HTTP 401/403`).
- **`POST /v1/searches`**: Executes profile-driven web/portal searches (`{query, limit, include_domains?, exclude_domains?, scrape_options?}`) to discover candidate tender/RFP/grant URLs.
- **`POST /v1/scrapes`**: Retrieves the full original source page (`{url_to_scrape, formats: ["markdown"], llm_extract?, country?}`) so extraction operates on full tender text rather than search snippets.
- *(Client also supports `POST /v1/maps` for portal site mapping and `POST /v1/answers` for structured JSON answers.)*

### 7-Stage Procurement Radar Pipeline

```mermaid
flowchart LR
  S1["1. Profile<br/>Read catalog, industry, city/state"] --> S2["2. Search<br/>Olostep /v1/searches"]
  S2 --> S3["3. Explore<br/>Olostep /v1/scrapes (markdown)"]
  S3 --> S4["4. Extract<br/>Fields + INR budgets + dates + reqs"]
  S4 --> S5["5. Validate<br/>URL normalize & deduplicate"]
  S5 --> S6["6. Score<br/>Deterministic qualification"]
  S6 --> S7["7. Save<br/>Opportunity + EvidenceRecord"]
```

1. **Profile Query Construction (`_search_query`)**: Combines up to 3 products and 2 services from `business_products` / `business_services`, industry, opportunity type (`tender`/`rfp`/`grant`), keywords, and business `city`/`state` into a targeted procurement query.
2. **Source Search**: Calls `OlostepClient.search()` to gather matching public URLs and titles.
3. **Full-Page Retrieval**: Calls `OlostepClient.scrape(url, formats=["markdown"])` for each link. If a source page fails to scrape (e.g., `HTTP 502` or timeout), OpportunityOS does not fabricate details — it marks unreachable fields clearly.
4. **Structured Field Extraction (`extract_opportunity_from_source`)**:
   - Extracts: `title`, `organization` (buyer), `reference_number`, `published_at`, `deadline` (normalized ISO dates), `estimated_value` (parsing `₹`, `INR`, `Rs.`, `Lakh`, `Crore`), `location`, `industry`, `scope_of_work`, `contact_details`, `submission_details`, and typed requirements (`certification`, `license`, `registration`, `experience`, `location`, `document`, `financial`, `capability`).
   - Optionally refines fields via server-side LLM (`generate_text`) when configured, while **never inventing missing facts**.
   - Assigns an explicit **Evidence State** per field (`verified`, `extracted`, `needs_review`, `missing`, `conflicting`).
5. **Validation & Deduplication**: Normalizes URLs (`_normalize_url`) and checks existing `reference_number` / normalized `source_url` within the workspace to prevent duplicate opportunities.
6. **Deterministic Qualification**: Calls `run_qualification` to compute the 5-dimension fit score and mandatory eligibility status.
7. **Evidence Ledger Persistence**: Saves `Opportunity`, `OpportunitySource`, `OpportunityRequirement`, `OpportunityMatch`, and per-field `EvidenceRecord` rows containing verbatim source quotes, source URL, provider (`olostep`), and retrieval timestamp.

---

## 5. Deep Dive: How Crustdata Powers B2B Customer Radar

B2B Customer Radar is kept cleanly separate from Procurement Radar while sharing the same workspace and business profile, implemented in [crustdata/client.py](backend/app/integrations/crustdata/client.py) and [b2b_discovery_service.py](backend/app/services/b2b_discovery_service.py).

### Crustdata API Integration (`2025-11-01`)
- **Client**: `CrustdataClient` targeting `https://api.crustdata.com` with `authorization: Bearer <CRUSTDATA_API_KEY>` and `x-api-version: 2025-11-01`.
- **Supported Endpoints**:
  - `POST /company/search`: Hybrid query (`{search: {query, mode: "hybrid"}, limit}`) or structured `filters`, with automatic graceful fallback to basic fields if a workspace's Crustdata plan restricts extended fields.
  - `POST /company/enrich`: Full company firmographic enrichment by domain/name.
  - `POST /company/identify`: Resolve a company name or domain cleanly.
  - *(Also includes `POST /person/search` client support; never invents emails or contacts.)*

### B2B Discovery & Intelligence Pipeline

```mermaid
flowchart LR
  B1["Read Business Catalog & Target Industries"] --> B2["Crustdata /company/search"]
  B2 --> B3["Normalize Profile + Signals (HQ, Headcount, Funding, Revenue)"]
  B3 --> B4["Store Company + Provenance (EvidenceRecord)"]
  B4 --> B5["evaluate_company_suitability -> CompanyIntelligenceReport"]
  B5 --> B6["1-Click Convert Company -> CRM Lead"]
```

1. **Target Customer Profiling**: Reads the user's `business_products`, `business_services` (especially `target_industry` and `keywords`), and search criteria (`industry`, `location`, `keywords`).
2. **Company Search & Normalization (`parse_crustdata_company`)**: Supports both Crustdata nested (`basic_info`, `headcount`, `funding`, `locations`) and flat payloads, extracting:
   - `name`, `primary_domain`, `website`, `industries`, `headquarters` (city/state/country), `employee_count` & `range`, `1Y headcount growth rate`, `funding` (`last_round_type`, `total_investment_usd`, `last_round_date`), `revenue`, and `description`.
3. **Strict Anti-Hallucination Provenance**: Never fabricates email addresses, phone numbers, decision-makers, or buying intent. Every retrieved attribute is stamped with `source="crustdata"`, `source_url`, `last_enriched_at`, and `data_confidence` in `Company` + `EvidenceRecord`.
4. **Deterministic Suitability & Company Intelligence Report (`evaluate_company_suitability`)**: Matches the buyer's industry, description, and headquarters against the MSME's products, services, and `service_regions`, outputting a `CompanyIntelligenceReport` (`fit_score`, `matched_terms`, `industry_match`, `region_match`, `summary`, and explicit `data_gaps`).
5. **Lead Conversion**: Any discovered or enriched company converts directly into a tracked `Lead` linked via `company_id` for CRM outreach and follow-up scheduling.

---

## 6. Deterministic Eligibility & Weighted Scoring

Implemented in [matching_service.py](backend/app/services/matching_service.py), opportunity scoring is 100% deterministic in Python:

```text
score = 0.35 · product relevance
      + 0.25 · location suitability
      + 0.20 · eligibility
      + 0.10 · certifications and capabilities
      + 0.10 · deadline feasibility
```

- **Mandatory Override Rules**:
  - If any mandatory requirement is `not_matched` (e.g., missing required ISO certification, expired licence, or insufficient years of experience), `eligibility` is forced to `not_matched` and the overall score is **capped at 30**.
  - If any mandatory requirement is `needs_verification`, the overall score is **capped at 85** until verified by a human.
  - Expired deadlines score `0` on timing.
  - Keyword overlap alone never satisfies a certification or financial threshold requirement.

---

## 7. Proposal Studio & Evidence Discipline

Implemented in [proposal_service.py](backend/app/services/proposal_service.py) and [proposals.py](backend/app/api/routes/proposals.py):
- **12 Structured Sections** including `Cover Page`, `Executive Summary`, `Technical Approach`, `Compliance Matrix`, `Delivery Plan`, and `Commercial Summary`.
- **Grounded Generation**: Uses verified business facts (`Business`, `BusinessProduct`, `BusinessService`, `BusinessCertification`, `BusinessDocument`) + opportunity requirements. Supports server-side **OpenAI-compatible LLMs** or native **Google Gemini (`generateContent`)** — and falls back cleanly to structured templates when no LLM is configured.
- **Autosave, Versioning & Diffs**: Supports draft autosave without version bloat, explicit saves creating `ProposalVersion` snapshots, side-by-side section diffs, human approval gate (`pending_approval` → `approved` → `submitted`), and printable export.

---

## 8. Native Autonomous Execution Engine & Approval Centre

OpportunityOS removes external workflow dependencies like n8n/Zapier/Celery completely and runs automation natively inside [backend/app/engine/](backend/app/engine/) and [backend/app/worker.py](backend/app/worker.py):
- **Database-Backed `AutomationJob` Queue**: Priority + due-time ordering, `idempotency_key` deduplication, atomic claiming (`SELECT ... FOR UPDATE SKIP LOCKED` on PostgreSQL), and expired-lease crash recovery.
- **Timezone-Aware `JobScheduler`**: Supports recurring schedules (`Asia/Kolkata`, `UTC`, etc.) such as daily morning discovery, 10-day deadline scans, missing-document checks, weekday CRM follow-ups, and Monday weekly BD executive briefs.
- **Retry & Exponential Backoff (`RetryManager`)**: Retries transient errors with exponential backoff while failing permanent validation/config errors explicitly.
- **Human-Authorised `ApprovalManager`**: External commitments (`send_external_email`, `send_proposal_to_customer`, `submit_tender`) are blocked behind manager/owner approval bound to a **SHA-256 `payload_hash`** so payloads cannot be altered after approval.

---

## 9. Target Market & Adoption Strategy

OpportunityOS is built for an underserved multi-million-business B2B market:
- **Manufacturing & Industrial MSMEs**: Bidding on GeM, PSU, and state industrial development tenders requiring strict ISO/BIS/turnover checks.
- **IT Services, SaaS & System Integrators**: Qualifying government RFPs and enterprise RFQs while keeping compliance matrices accurate.
- **EPC, Engineering, Infrastructure & Healthcare Suppliers**: Tracking multi-certificate eligibility, 10–30 day submission horizons, and recurring follow-ups.
- **BD Consultants & Bid Management Agencies**: Operating multiple client businesses under strict per-workspace isolation and role-based permissions (`owner`, `administrator`, `manager`, `member`).

Because new workspaces provision in seconds with labelled sample data, deterministic qualification, and template proposals out of the box — and seamlessly scale up with server-side Olostep, Crustdata, Gemini/OpenAI, and Supabase PostgreSQL — adoption works both bottom-up for founders and top-down for multi-seat sales/bid teams.

---

## 10. System Architecture & Security Model

| Layer | Choice |
| --- | --- |
| **Frontend** | React 18, Vite, TypeScript, Tailwind CSS (with dedicated mobile responsive stylesheet `src/styles/mobile.css`), TanStack Query, React Router, React Hook Form + Zod, Recharts |
| **Backend API** | Python 3.11+, FastAPI, Pydantic v2, SQLAlchemy 2.0, Psycopg 3 (`psycopg[binary]`), Alembic, PyJWT, bcrypt |
| **Background Worker** | Standalone `python -m app.worker` process sharing PostgreSQL |
| **Primary Database** | **Supabase PostgreSQL** (Session Pooler with SSL) in production; SQLite supported locally |
| **Server-Side Integrations** | Olostep, Crustdata, OpenAI-compatible APIs, Google Gemini native API, Keploy |

### Security Principles
- **Zero Secrets in the Frontend**: No database credentials, provider API keys, or server environment variables are exposed in the React UI or sent to the browser. All database connections, Olostep scrapes, Crustdata enrichments, and LLM calls run strictly server-side.
- **Workspace Isolation & RBAC**: Every API query checks workspace membership (`X-Workspace-Id` / `BusinessMember`) and enforces minimum role requirements (`require_min_role`) on sensitive actions.
- **Session Auth**: bcrypt password hashing (enforcing 72-byte limit safely), HTTP-only cookies (`SameSite=None; Secure` in HTTPS production), and Bearer token support for cross-origin SPA hosting.

---

## 11. Database Schema (29 Tables + Supabase PostgreSQL)

All 29 tables are defined in `backend/app/models/` and tracked by Alembic (`f9db93cd08be` → `e6fc54617305`):
- **Users & Workspaces**: `users`, `businesses`, `business_members`, `business_products`, `business_services`, `business_certifications`, `business_documents`
- **Discovery & Qualification**: `opportunities`, `opportunity_sources`, `opportunity_requirements`, `opportunity_matches`, `evidence_records`, `discovery_jobs`, `saved_searches`
- **CRM & Proposals**: `companies`, `leads`, `lead_interactions`, `proposals`, `proposal_versions`
- **Agents & Native Automation**: `agents`, `agent_runs`, `workflows`, `workflow_runs`, `automation_jobs`, `approval_requests`
- **Operations & Audit**: `tasks`, `notifications`, `integrations`, `audit_logs`

Initialize a fresh Supabase project in seconds by running [backend/migrations/supabase_schema.sql](backend/migrations/supabase_schema.sql) in the Supabase SQL Editor or running `alembic upgrade head` in `backend/`.

---

## 12. Local Development, Environment & Deployment

### Quick Start
```bash
# 1. Backend API
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate  |  macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
# Optional: set DATABASE_URL in backend/.env to your Supabase Session Pooler URI
alembic upgrade head
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# 2. Native Worker (optional for background/scheduled jobs)
cd backend
python -m app.worker

# 3. Frontend
cd frontend
npm install
npm run dev
```
Open `http://localhost:3000`.

### Server Environment Variables (`backend/.env`, gitignored)
| Variable | Purpose |
| --- | --- |
| `ENV` | `development` or `production` |
| `DATABASE_URL` | Supabase PostgreSQL Session Pooler URI (`postgresql+psycopg://postgres.[REF]:[PASS]@aws-0-[REGION].pooler.supabase.com:5432/postgres?sslmode=require`) or leave blank in dev for SQLite |
| `SECRET_KEY`, `JWT_SECRET_KEY` | Distinct 32+ char random keys in production |
| `ACCESS_TOKEN_MINUTES`, `REFRESH_TOKEN_DAYS` | Token lifetimes (`60`, `14`) |
| `COOKIE_SECURE` | `true` behind HTTPS in production |
| `FRONTEND_URL` | Allowed CORS origin(s), e.g. `https://opportunuty-os.onrender.com` |
| `WORKER_POLL_INTERVAL` | Polling interval in seconds for `python -m app.worker` |
| `OLOSTEP_API_KEY` | Server-side Olostep procurement discovery key |
| `CRUSTDATA_API_KEY` | Server-side Crustdata B2B company intelligence key |
| `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL` | Server-side OpenAI-compatible LLM config |
| `GEMINI_API_KEY`, `GEMINI_MODEL`, `GEMINI_BASE_URL` | Server-side Google Gemini config |

### Render Deployment ([render.yaml](render.yaml))
1. **Supabase**: Run [backend/migrations/supabase_schema.sql](backend/migrations/supabase_schema.sql) and copy the Session Pooler URI.
2. **Backend Web Service**: Root `backend`, Build `pip install -r requirements.txt`, Start `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`, Health Check `/api/health`.
3. **Frontend Static Site**: Root `frontend`, Build `npm ci && npm run build`, Publish `dist`, Rewrite `/*` → `/index.html`, Env `VITE_API_BASE_URL=https://<your-backend>.onrender.com/api/v1`.

---

## 13. Automated Testing

```bash
cd backend
python -m pytest tests -q
```
Covers authentication & workspace isolation, deterministic matching & mandatory overrides, 13-parameter search filtering, Supabase PostgreSQL engine/pooling/SSL/migrations/persistence, SQLite migration utility, native job queue/locking/backoff/lease-recovery/approvals, and mocked Olostep/Crustdata/OpenAI/Gemini providers.
