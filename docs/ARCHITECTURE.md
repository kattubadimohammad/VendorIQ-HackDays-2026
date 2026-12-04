# VendorIQ — Architecture Overview

> **Prototype Boundary:** VendorIQ is a hackathon decision-support prototype built for Homingo Hack Days 2026. It is not a production procurement platform and does not verify external third-party laboratory registries or transmit supplier emails/purchase orders.

## Application structure

VendorIQ is a Python application with a 9-view Streamlit interface and SQLite persistence:

```text
app.py                     Streamlit entrypoint, cold-start DB init, cloud demo gate, 9-view router
cloud_demo.py              Opt-in isolated synthetic preview bootstrap (data/vendoriq_cloud_demo.sqlite)
config.py                  Validated environment/secrets configuration (APP_MODE, DB path precedence)
ui/
  views/                   Executive, Brief, Discovery, Evaluation, Evidence, Comparison, Copilot (+ Decision Brief), RFQ, Quotation views
  components.py            Workflow stepper, provenance/evidence legends, next-step guidance
  data_service.py          Dashboard-facing service facade
services/                  Deterministic evaluation, discovery, evidence, auditor, copilot, decision brief, RFQ, quotation services
core/                      Pydantic domain models, provenance classifications, exceptions
db/                        SQLite schema, connection handling, transactional repository & audit trails
scripts/                   CLI helpers (scripts/seed_demo.py for isolated synthetic DB creation)
utils/                     Upload size/extension/magic-byte validation and local file storage
```

## Main layers

- **UI (`app.py`, `ui/views/`):** Initializes the database schema before querying, enforces opt-in `VENDORIQ_CLOUD_DEMO_MODE` isolation when enabled, and routes across nine dashboard views (including empty-supplier safe handling in `evidence_view.py` and `quotation_view.py`).
- **Domain (`core/models.py`, `core/provenance.py`, `core/exceptions.py`):** Defines validated models including separated compliance fields (`supplier_declared_tds_available`, `supplier_declared_lab_report_available`, `has_tds_document`, `tds_human_reviewed`, `has_independent_lab_report`, `lab_report_human_reviewed`, `independently_verified`).
- **Services (`services/`):**
  - `discovery_service.py` — Candidate filtering and hard constraints.
  - `evaluation_engine.py` — Deterministic multi-industry and multi-geography scoring.
  - `evidence_service.py` & `data_quality_auditor.py` — 7-category evidence register and domain mismatch alerts.
  - `copilot_service.py` & `decision_brief_service.py` — Offline deterministic fallback (plus optional `ONLINE` Gemini synthesis) and read-only **Sourcing Decision Brief** aggregation.
  - `rfq_service.py` & `rfq_generator.py` — Local RFQ lifecycle, DOCX/PDF export, disqualification progression blocks.
  - `quotation_extractor.py`, `quotation_comparison.py`, `quotation_service.py` — Text PDF/XLSX extraction with provenance, static FX normalization, landed-cost completeness checks, non-compensable technical gates, and human award blocking.
- **Persistence (`db/schema.sql`, `db/connection.py`, `db/repository.py`):** Safe `CREATE TABLE IF NOT EXISTS` schema initialization, immutable quotation version history, RFQ state machine, and human sign-off audit trails.

## Workflow

```text
Sourcing Brief -> Supplier Discovery -> Supplier Evaluation
  -> Evidence & Trust -> Supplier Comparison
  -> AI Sourcing Copilot (+ Sourcing Decision Brief)
  -> RFQ Preparation -> Quotations & Analysis -> Human Award Gate
```

## Trust and decision controls

- Supplier evaluation is deterministic and explainable; AI assistance does not overwrite evaluation scores.
- Extracted supplier text declarations (`TDS attached`) never establish `has_tds_document=True`, human review, or `EvidenceStatus.VERIFIED`.
- Comparison tables display explicit document/verification state (`format_comparison_evidence_tier`) and never render `"VERIFIED (TDS)"` from `has_tds_document=True` alone.
- Buyer confirmation preserves `SELF_REPORTED` / `UNVERIFIED` evidence status and never sets `independently_verified=True`.
- Mandatory technical compliance is non-compensable: failed barrier limits set `technical_score=0.0` and block comparison recommendation, RFQ progression, and award approval.
- Missing freight, duties, or taxes are disclosed as incomplete and excluded from invented landed-cost math; static FX benchmarks are reference values, not live market feeds.
- For barrier packaging briefs, `accept_quotation_for_award` requires complete commercial inputs plus **both** `has_tds_document=True` and `has_independent_lab_report=True`. Zero automated POs or supplier emails are generated.

## Quotation document support

Deterministic extraction targets text-based PDF and OpenXML `.xlsx` files with field-level page/cell provenance. Scanned/raster PDFs and legacy binary `.xls` files are rejected or left for manual entry.

## Security and deployment

Keep `.env`, API keys, `.streamlit/secrets.toml`, `.sqlite` databases, generated RFQs, and uploaded quotations out of version control. Hosted deployments using `cloud_demo.py` or ephemeral local SQLite containers are demonstration previews only, not durable or production-grade environments.
