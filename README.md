# VendorIQ — Autonomous Procurement Intelligence

VendorIQ is an AI-assisted sourcing and procurement intelligence prototype built for **Homingo Hack Days 2026**. It helps buyers structure a sourcing brief, discover and evaluate supplier candidates, inspect evidence quality, compare suppliers, prepare RFQs, ingest quotations, compare commercial and technical terms, and keep procurement decisions under human control.

> **Prototype boundary:** VendorIQ is a decision-support prototype, not a supplier certification service or production procurement execution system. An evaluated candidate is not a verified, certified, qualified, or approved supplier. Supplier claims must be independently validated before commercial use. VendorIQ does not automatically contact suppliers, create purchase orders, or execute awards.

## Why VendorIQ

Sourcing teams need to connect requirements, supplier discovery, evaluation, evidence review, RFQ preparation, and quotation analysis. Fragmented information can make it difficult to distinguish supplier claims from verified evidence, compare quotations on a consistent basis, and identify mandatory technical risks.

VendorIQ brings these activities into one traceable workflow and makes information gaps and human approval points visible.

## End-to-end workflow

1. **Sourcing brief** — capture requirements, target industry/geography, technical needs, and evaluation weights.
2. **Supplier discovery** — identify and organize potential supplier candidates.
3. **Supplier evaluation** — apply deterministic, explainable multi-factor scoring.
4. **Evidence & trust** — distinguish verified, self-reported, unverified, missing, and synthetic information.
5. **Supplier comparison** — review candidate scores, profile completeness, and review flags side by side.
6. **AI sourcing copilot** — support natural-language brief extraction, candidate recommendations, and procurement questions using available records and scorecards.
7. **RFQ preparation** — prepare supplier-specific RFQ packages for buyer review and approval.
8. **Quotation analysis** — ingest supported PDF/XLSX quotations or manual entries, review extracted fields, normalize supported currencies, disclose incomplete landed costs, assess technical compliance, and support human decisions.

The dashboard provides nine views: Executive Overview, Sourcing Brief, Supplier Discovery, Supplier Evaluation, Evidence & Trust, Supplier Comparison, AI Sourcing Copilot, RFQ Preparation, and Quotations & Analysis.

## Trust, governance, and limitations

- Supplier scoring is deterministic and separate from AI assistance; AI does not set evaluation scores.
- Missing information is not proof of poor supplier quality or lack of capability.
- Self-reported claims are not independent verification.
- A populated profile or evidence category does not mean the claim is verified.
- Mandatory technical failures cannot be offset by a lower price.
- Exchange-rate benchmarks are static reference values, not live market rates.
- Missing freight, duties, taxes, or other landed-cost components are disclosed, not invented.
- Quotation extraction requires buyer review and confirmation.
- The parser targets text-based PDF and OpenXML XLSX; scanned/raster PDFs and legacy binary XLS are not supported.
- RFQ approval, supplier communication, and award decisions remain human-controlled. No automated supplier email, purchase order creation, or award execution is performed.

## Demo status and data disclosure

The reviewed demonstration uses **three synthetic supplier profiles** and a synthetic flexible barrier packaging sourcing brief. Supplier names, domains, and project records are fictional demonstration data, not real supplier endorsements or live supplier search results.

The demonstrated runtime is **Local SQLite Read Mode** with zero active network calls. The displayed **0.6 Crustdata API credits** are historical search usage, not current dashboard activity. The AI Sourcing Copilot screen displayed **Deterministic Fallback Parser**; do not interpret this as proof of a live AI model call.

The demo database is local and intentionally excluded from source control. A hosted demo must be provisioned with synthetic data through a deliberate, isolated setup process. Do not assume the local SQLite database will be present or persist on a hosted platform.

## Technology

Python, Streamlit, SQLite, Pydantic, Pandas, Plotly, python-docx, ReportLab, and pytest. Pinned dependencies are listed in `requirements.txt`.

## Run locally

Clone the repository:

```powershell
git clone https://github.com/kattubadimohammad/VendorIQ-HackDays-2026.git
cd VendorIQ-HackDays-2026
```

Create and activate a virtual environment (Windows PowerShell):

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
```

Copy `.env.example` to `.env`. The default is OFFLINE mode; API keys are not required for the offline fallback. Never commit `.env` or share secrets.

Start the dashboard:

```powershell
streamlit run app.py
```

Open the local URL printed by Streamlit (normally http://localhost:8501).

## Tests and database isolation

The latest recorded safe local regression run on the final QA code was **230 passed, 14 deselected**. The deselected tests are live dashboard/database integration tests; this result must not be described as a complete full-suite pass. No GitHub Actions status result was reported for the final QA commit.

To run the same safe subset:

```powershell
python -m pytest -q -k "not TestLiveDashboardIntegration and not TestLiveDatabaseDiscoveryIntegration and not TestLiveDatabaseEvidenceIntegration"
```

For manual QA, point the app to a dedicated synthetic or temporary SQLite file rather than the default database. Example PowerShell:

```powershell
$env:VENDORIQ_DB_PATH = "data/vendoriq_demo.sqlite"
python -c "from config import settings; print('Active DB:', settings.effective_database_path); print('Production DB:', settings.is_production_database)"
streamlit run app.py
```

Confirm that `Production DB: False` is shown before demo use. Never run demo or test workflows against a production database. The `data/`, `storage/`, SQLite databases, local settings, and secrets are intentionally excluded from Git.

## Documentation

- [Problem statement](docs/PROBLEM_STATEMENT.md)
- [Architecture](docs/ARCHITECTURE.md)
- [Demo script](docs/DEMO_SCRIPT.md)
- [Submission checklist](docs/SUBMISSION_CHECKLIST.md)
- [Demo data notes](demo_data/DEMO_DATA_NOTES.md)

## Deployment note

Streamlit Community Cloud can deploy an app from a GitHub repository, but VendorIQ's hosted demo is **not yet verified**. Before publishing a live URL, provision the isolated synthetic demo database, confirm all required files and dependencies, configure any required secrets through the hosting platform's secret manager, and verify database behavior across app restart/redeploy. Do not commit SQLite databases, API keys, `.env`, or `.streamlit/secrets.toml`. Hosted local storage may be ephemeral; use a deliberate persistence strategy if the demo needs data to survive restarts.

## Responsible use

Use synthetic or explicitly authorized data for demonstrations. Do not upload confidential employer information, personal data, API keys, supplier quotations, or internal procurement records to this public repository.
