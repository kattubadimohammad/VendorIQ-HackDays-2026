# VendorIQ — Your AI Sourcing Partner

VendorIQ is an AI-assisted sourcing and procurement intelligence prototype built for **Homingo Hack Days 2026**. It helps buyers structure a sourcing brief, discover and evaluate supplier candidates, inspect documentary evidence and audit lineage, synthesize a read-only **AI Sourcing Decision Brief**, prepare supplier-specific RFQs, ingest quotations, compare commercial and technical terms, and record human-controlled award or rejection decisions.

> **Important Prototype & Truth-in-Evidence Notice:** VendorIQ is a **hackathon decision-support prototype**, **not a production system**. It does **not** perform live third-party supplier verification, accredited lab authentication, automated supplier messaging, or automated purchase-order creation. An evaluated candidate is **never** automatically approved, certified, or verified.

---

## Key Capabilities & Dashboard Views

`app.py` initializes the SQLite schema safely on startup and routes across **9 Streamlit views** (`ui/views/`):

1. **Executive Overview** (`executive_view.py`) — Summarizes active brief criteria, evaluated candidate counts, data-quality review flags, and system/database runtime status.
2. **Sourcing Brief** (`brief_view.py`) — Captures project scope, target industries/geographies, mandatory specifications, and explicit scoring weights (`SourcingCriteria` / `ScoringWeights`).
3. **Supplier Discovery** (`discovery_view.py`) — Filters candidate profiles by keywords, headcount range, hard constraints, and provenance (`LIVE` vs `SYNTHETIC` / mock), with shortlist persistence.
4. **Supplier Evaluation** (`evaluation_view.py`) — Applies deterministic, explainable multi-factor scoring (`services/evaluation_engine.py`) across multi-industry and multi-geography criteria, keeping profile completeness separate from Evidence & Trust status.
5. **Evidence & Trust** (`evidence_view.py`) — Tracks 7 structured evidence categories (`VERIFIED`, `SELF_REPORTED`, `UNVERIFIED`, `MISSING`), missing-document checklists, and domain mismatch audit warnings via `services/evidence_service.py` and `services/data_quality_auditor.py`. Handles empty supplier databases cleanly without tracebacks.
6. **Supplier Comparison** (`comparison_view.py`) — Side-by-side comparison matrix across up to 5 candidates, factor breakdowns, and audit flags.
7. **AI Sourcing Copilot** (`copilot_view.py`) — Supports offline deterministic fallback and optional Gemini synthesis across 4 tabs:
   - Natural Language Brief Builder
   - AI Candidate Recommendations (strictly read-only relative to deterministic scores)
   - Interactive Procurement Chat grounded in the active SQLite database
   - **Sourcing Decision Brief** (`services/decision_brief_service.py`) — Read-only synthesis consolidating brief fit, mandatory requirement gates, evidence gaps, RFQ/quotation status, commercial/technical risks, and next buyer actions
8. **RFQ Preparation** (`rfq_view.py`) — Manages the human-controlled 7-step local SQLite RFQ lifecycle (`DRAFT -> PENDING_APPROVAL -> APPROVED -> SENT -> RESPONSE_RECEIVED -> CLOSED`), DOCX/PDF export generation, competitor/score redaction, and blocking of RFQ progression when a supplier has a mandatory technical disqualification.
9. **Quotations & Analysis** (`quotation_view.py`) — 5-tab workflow (`Ingestion & Extraction`, `Review & Human Confirmation`, `Side-by-Side Comparison`, `Deterministic Recommendations`, `Human Approval & Award Gate`) supporting text-based PDF/OpenXML `.xlsx` parsing with page/cell provenance, manual entry, currency normalization, explicit disclosure of incomplete landed costs, Truth-in-Evidence separation, non-compensable technical disqualification, and mandatory human award blocking.

---

## Architecture Overview

```text
app.py                         # Streamlit entrypoint, mode/DB guards, navigation across 9 views
├── cloud_demo.py              # Opt-in synthetic cloud demo database bootstrap (data/vendoriq_cloud_demo.sqlite)
├── config.py                  # Pydantic Settings (APP_MODE, DB path precedence, API key SecretStr wrappers)
├── core/
│   ├── models.py              # Validated Pydantic models (briefs, suppliers, quotes, decision brief, gates)
│   ├── provenance.py          # Data provenance classifications & lineage helpers
│   └── exceptions.py          # Explicit validation & operational errors
├── db/
│   ├── connection.py          # SQLite connection management & safe table initialization
│   ├── schema.sql             # Relational schema
│   └── repository.py          # CRUD, versioning, shortlists, RFQs, quotations, audit trail
├── services/
│   ├── discovery_service.py   # Deterministic candidate filtering & hard-constraint screening
│   ├── evaluation_engine.py   # Deterministic multi-industry & multi-geography scoring
│   ├── evidence_service.py    # 7-category evidence register & documentary gap checklists
│   ├── data_quality_auditor.py# Domain mismatch & record completeness checks
│   ├── copilot_service.py     # Offline deterministic fallback + optional Gemini NL/chat helpers
│   ├── decision_brief_service.py # Read-only Sourcing Decision Brief aggregator
│   ├── rfq_service.py & rfq_generator.py # Local RFQ lifecycle, DOCX/PDF rendering
│   └── quotation_extractor.py, quotation_comparison.py, quotation_service.py
├── ui/
│   ├── data_service.py        # Dashboard service facade
│   ├── components.py          # Workflow stepper, score/evidence legends, disclaimers
│   └── views/                 # 9 Streamlit view modules + empty-state handling
├── scripts/
│   └── seed_demo.py           # CLI helper to seed a clean, isolated synthetic SQLite demo DB
└── utils/
    └── file_storage.py        # File extension, magic-byte, size, and path-traversal validation
```

---

## Procurement Workflow, Evidence Controls, RFQ Safeguards & Award Gate

- **Deterministic Evaluation vs. AI Assistance**: Evaluation weights and scores are computed deterministically (`services/evaluation_engine.py`); AI Copilot never overrides supplier scores or fabricates missing records.
- **Truth-in-Evidence Separation**:
  - VendorIQ separates **(1) supplier statements in quotation text** (`supplier_declared_tds_available`, `supplier_declared_lab_report_available`), **(2) recorded document presence / buyer inspection** (`has_tds_document`, `tds_human_reviewed`, `has_independent_lab_report`, `lab_report_human_reviewed`), and **(3) independent third-party verification** (`independently_verified` / `EvidenceStatus.VERIFIED`).
  - Extracting `"TDS attached"` or `"Independent laboratory report attached"` from a PDF/XLSX never marks evidence `VERIFIED` and never establishes human-reviewed authenticity.
  - Quotation comparison labels human-reviewed documents honestly (e.g., `TDS RECORDED (LAB MISSING / UNVERIFIED)` or `TDS + LAB REVIEWED (UNVERIFIED)`) and never displays `VERIFIED (TDS)` based on `has_tds_document=True` alone.
- **Non-Compensable Technical Gates & Cost Transparency**:
  - Failing a brief's mandatory technical barrier limit (for example, `OTR <= 1.0 cc/m2/day`) sets `mandatory_requirements_met=False` and `technical_score=0.0` (`NON_COMPLIANT_DISQUALIFIED`) regardless of lower unit price.
  - Missing freight, duties, or taxes are **never** assumed to be `0.0`; landed cost remains incomplete and candidates fall back to normalized base unit price comparison using static reference FX rates (not live market feeds).
- **RFQ Safeguards**:
  - `rfq_service.py` and `rfq_view.py` write local SQLite records and exportable DOCX/PDF packages only — zero unsolicited emails or external dispatch occur.
  - Internal scores and competing supplier identities are never included in supplier-facing RFQ exports.
  - Quotations carrying technical disqualification reasons block RFQ progression from entering review/approval/dispatch.
- **Human Approval & Award Gate**:
  - `accept_quotation_for_award` enforces non-compensable technical compliance, complete confirmed commercial terms (quoted quantity, MOQ, lead time, payment terms), and—for barrier packaging briefs—**both** human-reviewed Technical Data Sheet (`has_tds_document=True`) and human-reviewed independent laboratory OTR/WVTR evidence (`has_independent_lab_report=True`).
  - Accepting a candidate records an immutable audit trail entry in SQLite only; zero automated POs or contract executions take place.

---

## Setup Instructions & Environment Variables

### 1. Local Installation (Windows PowerShell)

```powershell
git clone https://github.com/kattubadimohammad/VendorIQ-HackDays-2026.git
cd VendorIQ-HackDays-2026

python -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
```

Copy `.env.example` to `.env` if you need custom local configuration (`OFFLINE` works with zero API keys). Never commit `.env`, `.streamlit/secrets.toml`, or `.sqlite` files.

### 2. Environment Variables (`config.py` & `.env.example`)

| Variable | Default | Purpose |
|---|---|---|
| `APP_MODE` | `OFFLINE` | `OFFLINE` (deterministic fallback, zero network calls) or `ONLINE` (enables optional Gemini / Crustdata APIs when valid keys exist). |
| `VENDORIQ_DB_PATH` | Unset | Recommended path for isolated demo/QA SQLite databases; takes precedence over `DATABASE_PATH`. |
| `DATABASE_PATH` | `vendoriq.sqlite` | Default database path used only when `VENDORIQ_DB_PATH` is unset. |
| `GEMINI_API_KEY` | Unset | Optional Google Gemini key (wrapped in `SecretStr`); only used when `APP_MODE=ONLINE`. |
| `CRUSTDATA_API_KEY` | Unset | Optional Crustdata enrichment key (wrapped in `SecretStr`); only used when `APP_MODE=ONLINE`. |
| `VENDORIQ_CLOUD_DEMO_MODE` | `"false"` (Streamlit secret) | Set `"true"` in `.streamlit/secrets.toml` / Streamlit Cloud Secrets to opt into isolated synthetic cloud demo seeding. |

---

## Synthetic Demo Modes (Isolated & Offline-Safe)

> **Synthetic Data & Offline Disclosure:** Both `scripts/seed_demo.py` and `cloud_demo.py` populate **100% fictional profiles and illustrative figures** (`DEMO-SYNTH-ALPHA`, `DEMO-SYNTH-BETA`, `DEMO-SYNTH-GAMMA`) matching `demo_data/quotation_scenario.csv`. All external API usage defaults to `APP_MODE=OFFLINE` with zero network calls.

### Option A: CLI Demo Seeder (`scripts/seed_demo.py`)

Creates an isolated synthetic database containing 1 fictional barrier-packaging brief (`BRIEF-SYNTHETIC-PACKAGING-01`, `OTR <= 1.0 cc/m2/day`), 3 synthetic suppliers (`DEMO-SYNTH-ALPHA`, `DEMO-SYNTH-BETA`, `DEMO-SYNTH-GAMMA`), and deterministic evaluation scorecards. It refuses `vendoriq.sqlite` and refuses already-populated databases:

```powershell
New-Item -ItemType Directory -Force data | Out-Null
.\.venv\Scripts\python.exe scripts\seed_demo.py --db data\vendoriq_demo.sqlite

$env:APP_MODE = "OFFLINE"
$env:VENDORIQ_DB_PATH = (Resolve-Path data\vendoriq_demo.sqlite).Path
.\.venv\Scripts\streamlit.exe run app.py
```

### Option B: Hosted / Opt-In Cloud Demo (`cloud_demo.py`)

When `VENDORIQ_CLOUD_DEMO_MODE = "true"` is configured in Streamlit secrets (see `docs/STREAMLIT_CLOUD_DEPLOYMENT.md`):

- `app.py` forces `APP_MODE=OFFLINE` and sets `VENDORIQ_DB_PATH` to `data/vendoriq_cloud_demo.sqlite` (explicitly rejecting `vendoriq.sqlite`).
- `ensure_cloud_demo_database` idempotently seeds the fictional brief, 3 synthetic suppliers, deterministic evaluations, 3 `SENT` RFQs, and 3 illustrative quotations (`Alpha` OTR `0.8`, `Beta` OTR `1.6` already `REJECTED`, `Gamma` OTR `0.9` INR `139.00` `EXW`).
- In `cloud_demo.py`, all 3 quotations preserve `has_tds_document=False`, `has_independent_lab_report=False`, `freight_charges=None`, and `taxes_and_duties=None` so barrier awards stay blocked and incomplete landed costs are honestly disclosed.
- Hosted container storage on Streamlit Community Cloud is ephemeral and may reset across restarts; use only for demonstration, never for real procurement workflows.

---

## Tests & Verification

Run the automated test suite in offline mode:

```powershell
$env:APP_MODE = "OFFLINE"
pytest -q
```

- Quotation parser scope: deterministic text-based `.pdf` and OpenXML `.xlsx` files only; scanned/raster PDFs and legacy binary `.xls` files are rejected or flagged for manual review.
- Supported file, size, magic-byte, and path-traversal checks live in `utils/file_storage.py`.
- Databases (`*.sqlite`), `.env`, `storage/`, and generated artifacts are excluded via `.gitignore`.

## Documentation & Responsible Use

- [Problem Statement](docs/PROBLEM_STATEMENT.md) | [Architecture](docs/ARCHITECTURE.md) | [Demo Script](docs/DEMO_SCRIPT.md)
- [Demo Runbook](docs/DEMO_RUNBOOK.md) | [Cloud Deployment Preview Guide](docs/STREAMLIT_CLOUD_DEPLOYMENT.md) | [Submission Checklist](docs/SUBMISSION_CHECKLIST.md)

Use fictional or explicitly authorized data only. Never upload confidential company records, personal data, real supplier quotations, or credentials to this repository or hosted preview.
