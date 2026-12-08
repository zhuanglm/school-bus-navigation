# PR #5 update on Oracle — 2026-12-08

## Latest update: same-position confirmation and stable outstanding items

- Current deployed code: `1cfec1906b7c67432290a66bb8f245b293bdca87`, including `81968d2` and the confirmed-stop read-only UI fix. PR #5 remains unmerged.
- Confirming a checked position without changing position/role saves the human decision and updates adjacent length classification without queuing a route calculation. Other outstanding items remain visible; actual position changes still trigger checks.
- Automatic point results use their own candidate inputs rather than the whole Run's confirmation list. During a necessary update, previous results remain visible with an updating label; approval still requires current checks.
- Backed up, deployed, ran `manage recheck-drafts` for the new rule/hash version and verified the queue completed; schema remains `0002`.
- Oracle isolated suite: **126 passed, 3 browser flows skipped (Node/Playwright unavailable), 9 subtests passed**. Local map/login/upload Node checks passed. Public HTTPS, login, access control, live frontend hashes and backup health passed.
- Version, point and student counts retained. Two legitimate user confirmations and a Run approval occurred during deployment; immutable decision snapshots reconstructed the exact pre-deployment human-point checksum, confirming those changes were user actions. The agent did not confirm or approve any real point/Run.
- Refresh the saved Run page to test. This is the latest runtime version; entries below are historical.

## Later update: optional notes and two-pane review

- Current deployed code: `f397c4238ad90eacfd7807db976da825f5592604`, including `a1c525a` and `f689ae4`. This supersedes the earlier deployment below; PR #5 is still unmerged.
- Changes: notes are always optional; save/confirmation outcomes appear beside their controls; wide-screen map/review panes scroll independently, and review-pane position is retained during refresh.
- Encrypted backup completed before deployment; schema remains `0002`. Ran `manage recheck-drafts` and verified the queue completed.
- All existing version, point, student and human-decision counts were preserved; checksum of human positions, point state, roles and decision references matched before/after.
- Public HTTPS/login/access control, Saved Runs, live frontend code/style hashes, active services and backup freshness verified. Local map/login/upload Node checks passed.
- Oracle isolated suite: **124 passed, 3 browser flows skipped (Node/Playwright unavailable), 9 subtests passed**.
- No PDF/student dataset transferred, no real point confirmed, and no Run approved by the agent. Existing saved data can be reopened without uploading again.

## Earlier deployment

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
