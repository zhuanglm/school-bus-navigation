# PR #5 update on Oracle — 2026-12-08

- Deployed commit: `96f22263e88aec514310514261295bb7676ce2da`.
- PR #5 remains open and unmerged.
- Existing HTTPS URL/login unchanged: https://zlm-oracle.duckdns.org:5050/school-nav/upload/library
- Encrypted backup completed before the release update; schema remains `0002`.
- Ran `python -m backend.manage recheck-drafts` for both existing drafts, drained/verified rechecks; no queued/running tasks remained.

## Verified behavior

- Matching routes with both endpoints confirmed by a person record length differences without a second confirmation.
- With an endpoint only automatically normal, a length difference over 30 m remains available for one-click confirmation per the route book; a note is optional.
- Route problems remain independent; length confirmation never changes a point into a human-confirmed point.
- On the real saved ISA.001 draft, five segment lengths are normal and one length difference is recorded only; there are no open blocking issues. No user route was approved by the agent.
- Version, point, student and human-decision counts stayed unchanged, and the checksum of human point positions, state, roles and decision references matched before and after.
- Public HTTPS, login, access control, Saved Runs and live frontend asset hashes passed; backup is fresh and pruning healthy.
- Oracle isolated tests: **123 passed, 3 browser flows skipped (Node/Playwright unavailable), 9 subtests passed**. Local map, login and upload Node checks passed.

No PDF or student dataset was transferred for this deployment. Existing saved routes can be reopened without uploading again. Previous releases and encrypted backups remain available; backups are server-local, with the existing retention policy.
