# VendorIQ — Final Demo Runbook

**Purpose:** rehearse a repeatable 5–7 minute demonstration using synthetic data only.

## Safety first

1. Never use the production database `vendoriq.sqlite` for rehearsal.
2. Use a new isolated database seeded by the committed synthetic-data script.
3. Set `APP_MODE=OFFLINE` and `VENDORIQ_DB_PATH` before launching Streamlit.
4. Confirm the dashboard sidebar identifies the active database as **Isolated**.
5. Use only the fictional suppliers and illustrative quotations described below. Do not use Walmart data, real supplier quotations, personal data, or confidential files.
6. Keep `.env`, API keys, database files, uploaded quotations, and generated RFQ documents out of screenshots and recordings.

## Create a fresh synthetic demo database

Run these commands from the repository root in Windows PowerShell:

```powershell
New-Item -ItemType Directory -Force data | Out-Null
.\.venv\Scripts\python.exe scripts\seed_demo.py --db data\vendoriq_demo.sqlite
$env:APP_MODE = "OFFLINE"
$env:VENDORIQ_DB_PATH = (Resolve-Path data\vendoriq_demo.sqlite).Path
.\.venv\Scripts\streamlit.exe run app.py
```

The seeder refuses the production database filename and refuses to add data to a database that already contains suppliers or briefs. It creates one fictional sourcing brief, three fictional supplier profiles, and deterministic evaluation scorecards. Confirm the sidebar shows the isolated demo database before proceeding.

For a completely fresh rehearsal, stop Streamlit and use a new database filename, or remove only the previous synthetic demo database after confirming its exact path. Never delete or overwrite `vendoriq.sqlite`.

## Synthetic quotation scenario

A buyer is sourcing flexible barrier packaging for India. Three fictional supplier candidates submit illustrative quotations. The scenario's mandatory OTR ceiling is 1.0 cc/m²/day.

Use `demo_data/quotation_scenario.csv` as a reference sheet. It is not a supported upload format. Enter values manually in **Quotations & Analysis → Ingestion & Extraction → Manual Proposal Entry**, following the labels shown in the current UI.

| Supplier alias | Currency / unit price | OTR claim | Scenario note |
|---|---:|---:|---|
| Alpha Barrier Films | USD 1.52 | 0.8 | Within the illustrative OTR limit; no TDS supplied |
| Beta Green Packaging | USD 1.28 | 1.6 | Fails the illustrative mandatory OTR limit despite the lowest price |
| Gamma Flexible Films | INR 139.00 | 0.9 | Within the illustrative OTR limit; freight and duties/taxes not provided |

All names, prices, specifications, and claims are fictional. They are not market benchmarks, supplier recommendations, real offers, or independently verified product performance.

## Manual-entry and landed-cost rules

For each supplier:

- Select the matching synthetic supplier and sourcing brief.
- Enter only values present in the synthetic scenario sheet.
- Leave optional fields blank when the scenario does not provide them.
- Do not invent freight, duties, taxes, payment terms, Incoterms, lead times, MOQ, or other commercial terms.
- **Never enter zero as a substitute for an unknown freight or tax value.** If the application requires a numeric value and offers no way to represent “not provided,” stop that part of the demo and report the limitation rather than misrepresenting the quote.
- Leave **Authentic TDS Attached** unchecked because no actual TDS documents are included.
- Do not mark supplier capability, certifications, or performance claims as independently VERIFIED.
- Review extracted or manually entered values and complete buyer confirmation steps only when the values are supported by the synthetic scenario.
- If a required field has no supported scenario value, do not fabricate one to complete the workflow.

## Demo sequence

1. **Executive Overview:** introduce the sourcing brief and clarify that the supplier records are synthetic candidates.
2. **Sourcing Brief:** explain the target requirement and scoring criteria.
3. **Supplier Discovery and Evaluation:** show candidate profiles and deterministic score factors. Explain that missing data is not proof of poor supplier quality and a score is not certification.
4. **Evidence & Trust:** distinguish verified, self-reported, unverified, missing, and synthetic information.
5. **RFQ Preparation:** show the draft, review, and approval controls. Do not dispatch an RFQ.
6. **Quotations & Analysis:** enter the three synthetic quotations where the UI supports the supplied values. Review provenance and buyer confirmation.
7. **Comparison:** demonstrate that Beta's lower illustrative price does not compensate for a mandatory OTR failure. Explain that Alpha and Gamma's claims are not independently verified without TDS/lab evidence, and Gamma's landed cost is incomplete because freight and duties/taxes are not provided.
8. **Human decision gate:** show the approval control, but do not claim a real supplier award or create a purchase order.

## Suggested narration

“VendorIQ makes sourcing trade-offs visible. Beta has the lowest illustrative price, but its stated OTR value fails the mandatory scenario threshold. Alpha and Gamma have illustrative claims within the threshold, but no TDS or lab evidence is attached, so those claims are not independently verified. Gamma's freight and duties are not provided, so its landed cost is incomplete. A buyer must obtain evidence and approve any final decision.”

## Stop conditions

Stop the demo rather than improvising if:

- the active database is not clearly isolated;
- real supplier or confidential employer data appears;
- quotation defaults have not been replaced with supported scenario values;
- the UI implies unsupported verification;
- a technically non-compliant quotation is presented as eligible;
- unknown landed-cost components are silently treated as zero confirmed cost;
- a required field would force you to invent a value.

## Rehearsal status

The repository contains the synthetic demo seeder and scenario reference sheet. A successful local seed, browser rehearsal, and recording must be completed before describing the demo as rehearsed or the demo video as ready.
