# VendorIQ — Hackathon Submission Checklist

Last reviewed: 4 December 2026

## Repository and documentation
- [x] Public GitHub repository created.
- [x] Application source, tests, and requirements committed.
- [x] Local secrets, databases, generated RFQs, and local storage excluded by .gitignore.
- [ ] Add final pitch deck to the repository or submission portal.
- [ ] Confirm README setup instructions on a clean environment.
- [ ] Add a demo video or screenshots if accepted by the hackathon.

## Quality assurance
- [x] Local full test suite passed on 4 Dec 2026: 255 tests (36.99 seconds; user-reported).
- [x] GitHub Actions "VendorIQ tests" passed for commit 7814ff6693bb591261178864899ded0ed090f735 (workflow run #96).
- [x] Browser walkthrough on isolated synthetic database: quotation intake, missing-field provenance, incomplete landed-cost disclosure, mandatory OTR disqualification, deterministic recommendation, and human award block.
- [x] Human award/rejection justification fields display blank by default; award action remains disabled while commercial and technical gates are unmet.
- [ ] Verify upload size/type validation and malformed/unsupported file handling in the browser.
- [ ] Rehearse all dashboard views on the current commit, including a clean first-run experience.
- [ ] Verify the complete three-supplier quotation scenario end-to-end; current browser walkthrough persisted one synthetic Alpha quotation only.
- [ ] Confirm no secrets or private data are present in the public repository with a final repository scan.

## Demonstration
- [x] Synthetic-only demo database bootstrap script is committed and has been executed locally.
- [x] Isolated database confirmed in the browser: vendoriq_phase_d_final_02.sqlite; APP_MODE OFFLINE; zero active network calls.
- [x] Demonstrated that missing OTR evidence blocks award eligibility and that a low base price cannot offset a mandatory technical failure.
- [ ] Complete a full 5–7 minute rehearsal using docs/DEMO_SCRIPT.md and docs/DEMO_RUNBOOK.md.
- [ ] Capture final screenshots or demo video.
- [ ] Show evidence provenance and candidate status in the final recording.
- [ ] Show missing landed-cost inputs and the human approval gate in the final recording.
- [ ] Avoid claiming supplier approval or certification without independent proof.

## Deployment
- [ ] Check current free-tier limits and terms before choosing a host.
- [ ] Confirm the app can run with offline fallback and no paid API.
- [ ] Configure secrets through the host's secret manager, never in Git.
- [ ] Configure persistent storage for SQLite or use an appropriate managed database.
- [ ] Test restart/redeploy behavior and data persistence.
- [ ] Record a live URL only after successful deployment and smoke testing.

## Final submission
- [ ] Verify official Homingo submission requirements and deadline in the participant portal.
- [ ] Submit the repository URL.
- [ ] Submit a deployed demo URL if required and available.
- [ ] Submit pitch deck/demo video if required.
- [ ] Save submission confirmation.

A checked item means the action has been completed based on the current project record. Pending items must not be represented as complete.
