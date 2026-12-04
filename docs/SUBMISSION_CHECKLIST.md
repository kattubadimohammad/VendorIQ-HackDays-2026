# VendorIQ — Hackathon Submission Checklist

Last reviewed: 4 December 2026  
Active branch: `feature/cloud-demo-deployment` (`209e030b3b3e55305e76b26836ab129f035ae137` prior to Phase 3 docs commit)

> **Status Policy:** Only actions directly completed and verified on the active branch are checked (`[x]`). Pending, unverified, or operational submission tasks remain unchecked (`[ ]`). VendorIQ is presented strictly as a decision-support prototype, not a production system.

---

## Repository and Documentation
- [x] Public GitHub repository created (`kattubadimohammad/VendorIQ-HackDays-2026`).
- [x] Application source, deterministic services, UI views, tests, and pinned `requirements.txt` committed.
- [x] `.sqlite` databases, `.env`, `.streamlit/secrets.toml`, `storage/`, and generated RFQs excluded by `.gitignore`.
- [x] `README.md`, `docs/ARCHITECTURE.md`, and `docs/DEMO_SCRIPT.md` updated to accurately document implemented capabilities, **Sourcing Decision Brief**, `cloud_demo.py`, `scripts/seed_demo.py`, env vars, and prototype/Truth-in-Evidence boundaries.
- [ ] Add final pitch deck to the submission portal or repository deliverables.
- [ ] Verify clean-clone setup instructions (`python -m venv .venv`, `pip install -r requirements.txt`, `scripts/seed_demo.py`, `streamlit run app.py`) on a fresh machine/container.
- [ ] Add recorded demo video / screenshots if accepted by the hackathon portal.

---

## Engineering & Quality Assurance
- [x] **Phase 1 Truth-in-Evidence fixes implemented and verified** (`daefd2b`):
  - Separated supplier quote text claims (`supplier_declared_tds_available`, `supplier_declared_lab_report_available`), buyer documentary review (`has_tds_document`, `tds_human_reviewed`, `has_independent_lab_report`, `lab_report_human_reviewed`), and independent verification (`independently_verified`).
  - Stopped PDF/XLSX extraction from auto-setting `EvidenceStatus.VERIFIED` or `has_tds_document=True` / `has_independent_lab_report=True`.
  - Removed misleading `"VERIFIED (TDS)"` label in `ui/views/quotation_view.py` Tab 3 comparison (`format_comparison_evidence_tier`).
  - Preserved Alpha/Gamma two-document barrier award blocks and Beta's non-compensable OTR disqualification (`tests/test_phase1_truth_in_evidence.py`).
- [x] **Phase 2 empty-supplier UI resilience implemented and verified** (`209e030`):
  - Verified `Evidence & Trust` and `Quotations & Analysis` render clear empty-state guidance when `suppliers=[]` with zero `KeyError` or `NoneType` tracebacks.
  - Verified all 9 dashboard views render without runtime exceptions on both an empty SQLite DB and an isolated `cloud_demo.py` DB via `streamlit.testing.v1.AppTest` (`tests/test_phase2_empty_suppliers.py`).
- [x] Full automated test suite passed locally after code changes under `APP_MODE=OFFLINE`: **`278 passed in 53.17s`** (0 failed, 0 skipped; verified at `209e030` with `vendoriq.sqlite` SHA-256 unchanged: `8E78A8B93AD80F9350007D331629F6CB91F4004EF851CF7746BFFAE0E4FAA8EA`).
- [ ] Check GitHub Actions `VendorIQ tests` workflow status after pushing Phase 3 documentation commit.
- [ ] Rehearse file size/type rejection and malformed/scanned PDF error handling live in a browser session.
- [ ] Run a final repository grep/secrets scan before final submission to confirm zero leaked credentials or confidential records.

---

## Demonstration Readiness
- [x] Isolated synthetic bootstrap scripts verified (`scripts/seed_demo.py` and opt-in `cloud_demo.py` using `data/vendoriq_cloud_demo.sqlite` in `APP_MODE=OFFLINE`).
- [x] Confirmed synthetic Alpha/Beta/Gamma scenario preserves missing freight/duties disclosure, Beta OTR disqualification (`1.6 > 1.0`), and Alpha/Gamma barrier award block when TDS/lab reports are absent.
- [ ] Complete a full timed 5–7 minute rehearsal following updated `docs/DEMO_SCRIPT.md` (including **AI Sourcing Copilot -> Sourcing Decision Brief**).
- [ ] Capture final screenshots / demo video showing provenance badges, non-verified claims disclosure, incomplete landed costs, Sourcing Decision Brief, and blocked/gated award controls.

---

## Cloud Preview & Deployment
- [x] Opt-in cloud preview isolation code implemented (`VENDORIQ_CLOUD_DEMO_MODE`, forces `APP_MODE=OFFLINE`, refuses `vendoriq.sqlite`).
- [ ] Verify live Streamlit Community Cloud preview on `feature/cloud-demo-deployment` after final push, including restart/redeploy reset behavior (`data/vendoriq_cloud_demo.sqlite` re-bootstrap).
- [ ] Confirm live preview does not display errors or hit resource limits across all 9 pages.

---

## Git & Final Submission
- [ ] Review `feature/cloud-demo-deployment` diff and decide whether to open/merge PR into `main` prior to judging (currently kept unmerged per workflow instructions).
- [ ] Confirm official Homingo Hack Days 2026 submission requirements and 6 December 2026 deadline details in participant portal.
- [ ] Submit repository URL, deployed preview URL (if tested and active), and pitch deck / demo video.
- [ ] Archive submission confirmation receipt.
