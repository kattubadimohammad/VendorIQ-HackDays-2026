# VendorIQ — Demo Script

Suggested walkthrough: 5–7 minutes. Use an isolated synthetic SQLite database (`scripts/seed_demo.py` or opt-in `cloud_demo.py`) and keep `APP_MODE=OFFLINE`. Never use confidential supplier, customer, or employer data.

> **Disclosure:** All demo profiles (`DEMO-SYNTH-ALPHA`, `DEMO-SYNTH-BETA`, `DEMO-SYNTH-GAMMA`), prices, and barrier claims are **100% synthetic**. Supplier text claims and buyer review checkboxes do not represent live third-party certification or laboratory verification. VendorIQ is an evaluation and decision-support prototype, not a production system.

---

## Pre-Demo Setup (Offline Isolated Demo)

- **Local isolated CLI seed:** Run `python scripts/seed_demo.py --db data/vendoriq_demo.sqlite`, set `$env:APP_MODE = "OFFLINE"` and `$env:VENDORIQ_DB_PATH = "data/vendoriq_demo.sqlite"`, and launch `streamlit run app.py`.
- **Or hosted/opt-in synthetic preview (`cloud_demo.py`):** Configure Streamlit secret `VENDORIQ_CLOUD_DEMO_MODE = "true"` so `app.py` forces `APP_MODE=OFFLINE`, uses `data/vendoriq_cloud_demo.sqlite` (refusing `vendoriq.sqlite`), and seeds the synthetic brief, 3 synthetic suppliers, 3 `SENT` RFQs, and 3 illustrative quotations (`Alpha`, rejected `Beta`, `Gamma`).

---

## 1. Opening (30 seconds)
> “VendorIQ is an AI-assisted sourcing decision-support prototype. It connects the sourcing brief, deterministic supplier screening, evidence review, an aggregated Sourcing Decision Brief, RFQ governance, and quotation comparison in one traceable workflow—supporting buyer judgment without automating supplier contact or purchase orders.”

---

## 2. Executive Overview & Sourcing Brief (60 seconds)
- Open **📊 Executive Overview**: point out the active database badge in the sidebar (`vendoriq_cloud_demo.sqlite` or `vendoriq_demo.sqlite` labelled **Isolated**), `Offline SQLite Demo Mode`, `0 Active Network Calls`, and candidate status `EVALUATED_CANDIDATE`.
- Open **📋 Sourcing Brief**: show structured criteria (`Packaging and Containers Manufacturing`, `India`), explicit scoring weights, and the mandatory technical limit (`OTR <= 1.0 cc/m2/day`).
- Clarify that candidates remain evaluated candidates—never pre-approved or certified suppliers.

---

## 3. Supplier Discovery, Evaluation & Evidence & Trust (75 seconds)
- In **🔍 Supplier Discovery** and **🏆 Supplier Evaluation**: show deterministic multi-factor scoring and highlight that Profile Completeness is tracked separately from **Evidence & Trust**. Missing fields are disclosed honestly rather than penalized as negative quality.
- In **🛡️ Evidence & Trust**: walk through the 7-category evidence register (`VERIFIED`, `SELF_REPORTED`, `UNVERIFIED`, `MISSING`), missing-document checklists, and domain audit alerts. Emphasize that directory profiles and supplier claims remain unverified without documentary proof.

---

## 4. AI Sourcing Copilot & Sourcing Decision Brief (60 seconds)
- Open **🤖 AI Sourcing Copilot**: note the Grounded AI Safeguards banner naming the active SQLite file and offline deterministic fallback (`APP_MODE=OFFLINE` requires zero paid API calls).
- Switch to the **📑 Sourcing Decision Brief** tab:
  - Generate the read-only **Sourcing Decision Brief**.
  - Point out how it consolidates brief fit, mandatory gate checks (showing why `Alpha` and `Gamma` lack reviewed TDS/lab evidence and why `Beta` failed OTR), missing information, commercial/technical risks, and prioritized next buyer actions—without modifying scores or fabricating facts.

---

## 5. RFQ Preparation Safeguards (45 seconds)
- Open **📝 RFQ Preparation**:
  - Show the 7-stage local SQLite workflow (`DRAFT -> PENDING_APPROVAL -> APPROVED -> SENT -> ...`) and DOCX/PDF export generation.
  - Emphasize two key controls: (1) zero automated emails are transmitted; (2) internal competitor names/scores are excluded from RFQ packages, and technically disqualified quotes (`Beta`) are blocked from RFQ progression.

---

## 6. Quotations & Analysis + Human Approval Gate (90 seconds)
- Open **💰 Quotations & Analysis** across its 5 tabs:
  1. **Ingestion & Extraction / Review**: show deterministic PDF/XLSX extraction with page/cell provenance, and note that a supplier statement such as `"TDS attached: Yes"` is recorded strictly as a **supplier claim (unverified)**—never auto-marked human-reviewed or `VERIFIED`. Point out the Tab 2 buyer-review checkboxes separately from third-party verification.
  2. **Side-by-Side Comparison**: show normalized pricing (`INR` converted using disclosed static reference FX benchmarks, not live feeds), explicit `"Incomplete (Missing Freight/Tax)"` landed-cost disclosure (never defaulted to `0.0`), the non-compensable failure on `Beta` (`1.6 cc/m2/day > 1.0`, `technical_score = 0.0`, `NON_COMPLIANT_DISQUALIFIED` despite `$1.28` lowest price), and honest Evidence Tier labels (`SELF-REPORTED` / `SUPPLIER-DECLARED ONLY (UNVERIFIED)` / `TDS + LAB REVIEWED (UNVERIFIED)`, never `VERIFIED (TDS)`).
  3. **Human Approval & Award Gate**: show that even for technically lower-OTR quotes (`Alpha` `0.8`, `Gamma` `0.9`), award submission remains **blocked** for barrier briefs until **both** a buyer-reviewed TDS and a buyer-reviewed independent laboratory report are recorded. Confirm that award acceptance creates no automated purchase orders.

---

## 7. Close (20 seconds)
> “VendorIQ keeps supplier claims, buyer review, third-party evidence gaps, missing freight/duties, and mandatory technical disqualifications explicit from initial brief through final award review—leaving high-stakes procurement accountability firmly in human hands.”

## Demo Safety Reminders
- Never upload real supplier quotations, employer data, `.env`, or API keys.
- Confirm the sidebar does not point to `vendoriq.sqlite` during rehearsal.
- Do not represent prototype controls, static FX benchmarks, or synthetic data as production deployment or verified supplier accreditation.
