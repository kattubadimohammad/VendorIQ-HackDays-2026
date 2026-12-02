# VendorIQ — Hackathon Submission Checklist

**Release candidate reviewed:** `0b805fff494bf6025a00135b01d27bcace584296` on `fix/qa-remediation-2026-11-25`.

## Repository and release governance

- [x] Public GitHub repository exists.
- [x] Application source, tests, requirements, and project documentation are committed.
- [x] Local secrets, databases, generated RFQs, and local storage are excluded from Git.
- [x] Phase 14 UI polish is integrated into the QA remediation branch.
- [x] Main branch remains unchanged; release candidate has not been merged.
- [ ] Review and approve Draft PR #1 before any merge to `main`.

## Automated quality assurance

- [x] Full automated test suite on the integrated release candidate: 237 passed, 0 failed, 0 skipped (reported local run).
- [x] GitHub Actions checks for the integrated commit completed successfully.
- [x] Streamlit AppTest smoke check: all 9 dashboard views rendered in OFFLINE mode against an isolated QA database (reported local run).
- [x] Streamlit HTTP health probe: health endpoint and dashboard returned HTTP 200 (reported local run).
- [x] Production database SHA-256 matched the approved baseline; SQLite integrity check returned `ok`; no foreign-key violations (reported local audit).
- [ ] Complete a human product-acceptance walkthrough of all five core capabilities on the integrated release candidate.
- [ ] Recheck PDF/XLSX upload validation, extraction review, and unsupported file handling in the browser.
- [ ] Confirm the end-to-end RFQ and quotation workflows using synthetic data.
- [ ] Review any acceptance-test defects and rerun relevant tests after approved fixes.
- [ ] Perform a final public-repository scan for secrets and private data.

### Subsequent follow-up validation (PR #3; separate branch)

- [x] Follow-up branch `fix/evidence-kpi-label-2026-11-30`, commit `1932df54613284fb8b237ec245261085f3a8b441`: targeted dashboard tests 10 passed and full suite 241 passed (34.50 seconds), reported from the developer's local environment.
- [x] GitHub Actions workflow run #58 passed for the same follow-up commit: https://github.com/kattubadimohammad/VendorIQ-HackDays-2026/actions/runs/46707852581.
- [ ] Integrate PR #3 into the release-candidate branch only after review and explicit project-owner approval; the 241-test result above is follow-up-branch evidence and does not change the historical 237-test result for the PR #1 release candidate.
- [ ] After integration, rerun the full suite and update this checklist with the final integrated commit and its CI run.

## Demo preparation

- [x] Synthetic demo seeder is present at `scripts/seed_demo.py`.
- [x] Synthetic quotation scenario reference sheet is present at `demo_data/quotation_scenario.csv`.
- [x] Demo data limitations and synthetic-only labeling are documented.
- [x] Demo walkthrough and runbook are documented.
- [ ] Run the seeder locally against a new isolated database.
- [ ] Rehearse the demo in a browser and verify every displayed value.
- [ ] Capture clean screenshots of the actual running application.
- [ ] Record and review the demo video.
- [ ] Ensure no credentials, private files, or confidential data appear in screenshots/video.
- [ ] Confirm that unknown freight, taxes, duties, and other landed-cost components are never represented as confirmed zero values.

## Documentation and presentation

- [x] Problem statement documented.
- [x] Architecture overview documented.
- [x] Demo script documented.
- [x] Demo runbook documented.
- [ ] Verify README instructions from a clean environment.
- [ ] Prepare final pitch deck or presentation if required by the participant portal.
- [ ] Prepare final project description, key features, impact, and limitations for the submission form.

## Deployment (only if required or useful)

- [ ] Confirm whether a deployed URL is required by the official submission rules.
- [ ] Check current free-tier limits and terms before selecting a host.
- [ ] If deployed, configure secrets through the host's secret manager, never in Git.
- [ ] Configure persistent storage for SQLite or use an appropriate managed database.
- [ ] Test restart/redeploy behavior and data persistence.
- [ ] Record a live URL only after successful deployment and smoke testing.

## Final submission

- [ ] Verify the official Homingo submission requirements and deadline in the participant portal.
- [ ] Submit the repository URL.
- [ ] Submit a deployed demo URL only if required and successfully tested.
- [ ] Submit pitch deck/demo video if required.
- [ ] Review all claims for accuracy; do not claim supplier verification, production readiness, or automated procurement execution.
- [ ] Save the submission confirmation.

A checked item means there is supporting project evidence or a reported verification result. Pending items must not be represented as complete.
