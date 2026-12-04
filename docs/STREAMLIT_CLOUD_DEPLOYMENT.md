# Streamlit Community Cloud Preview Deployment

This is an opt-in, synthetic-only preview deployment guide. It does not make VendorIQ production-ready.

## 1. Deploy from GitHub

1. Open https://share.streamlit.io/ and sign in with the GitHub account that can access this repository.
2. Select **Create app**.
3. Repository: `kattubadimohammad/VendorIQ-HackDays-2026`
4. Branch: `feature/cloud-demo-deployment`
5. Main file path: `app.py`
6. Choose **Deploy**.

Do not deploy `main` for this preview. The deployment-preparation branch is separate from the open Phase D and PDF-extraction pull requests.

## 2. Enable the synthetic demo

After the app is created, open **App settings → Secrets** and add:

```toml
VENDORIQ_CLOUD_DEMO_MODE = "true"
```

No Gemini or Crustdata key is required. Do not add production credentials or employer credentials.

When this setting is enabled, the app:
- forces `APP_MODE=OFFLINE`;
- uses `data/vendoriq_cloud_demo.sqlite`, not `vendoriq.sqlite`;
- creates one fictional sourcing brief, three fictional supplier profiles, and deterministic evaluation scorecards only when the database is empty;
- refuses to seed a populated database unless it already contains the exact expected synthetic supplier set and brief;
- does not call external supplier-search or AI APIs as part of the bootstrap.

If the secret is absent or false, cloud demo seeding stays disabled.

## 3. Smoke-test the preview

Confirm:
- the app loads and all dashboard navigation views open;
- the active database is `vendoriq_cloud_demo.sqlite` and is labelled isolated;
- three synthetic supplier candidates and one synthetic brief are present;
- the app reports `APP_MODE=OFFLINE`;
- no API keys are configured and no active external calls are made by the demo bootstrap;
- mandatory OTR failure and human approval controls remain enforced.

Use only the fictional data in the repository. Do not upload Walmart information, real supplier records, confidential quotations, personal data, or secrets.

## 4. Persistence and limitations

The hosted SQLite file is local to the Streamlit app container. Treat it as disposable preview data: hosting restarts, rebuilds, or platform lifecycle events may reset it. The app bootstraps the synthetic dataset again when the database is empty. Do not use this preview for real procurement records or operational workflows.

Text-based PDF and OpenXML XLSX quotation support still requires live browser testing. Scanned PDFs and legacy XLS files are not supported. Parsed quotation values require buyer review and confirmation.

## 5. Before final submission

- Complete a live browser walkthrough, including a synthetic quotation upload.
- Verify the app after a restart/redeploy.
- Confirm the official hackathon submission requirements and deadline.
- Keep PR #10 and PR #11 unmerged until the preview and final validation are reviewed.
