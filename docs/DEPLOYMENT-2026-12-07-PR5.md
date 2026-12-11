# PR #5 Oracle test deployment — 2026-12-07

- PR: https://github.com/zhuanglm/school-bus-navigation/pull/5
- Deployed code: `8c0eeba4b84f30dafb63955d3e6a2125434dd4ae`.
- PR remains open; this deployment does not merge it.
- Deployment completed around 19:34 America/Toronto, using the existing HTTPS URL and login.
- Test entry: https://zlm-oracle.duckdns.org:5050/school-nav/upload/library

## Sequence completed

1. Encrypted database backup before migration; previous code release retained.
2. Alembic migration `0001 → 0002`, verified directly in the database.
3. Start the new application and durable recheck worker.
4. Run `python -m backend.manage recheck-drafts`, then drain/verify the recheck queue.
5. Verify all existing drafts have current results; no queued or running rechecks remained at handoff.

Existing version, point, student and human-decision counts were preserved. A checksum over point IDs, versions, human decisions, human location state, selected positions and roles matched before and after the migration/recheck. The agent did not confirm points or approve a Run on behalf of the user. No PDF or student dataset was transferred for deployment.

## Verification

- Oracle isolated suite: **120 passed, 3 skipped; 9 subtests passed**. Skipped: Node/Playwright browser flows unavailable in this environment. Backup/restore tests ran with age.
- Map gestures, login UI and upload UI Node checks passed locally.
- Public trusted HTTPS, login form, secure session, access control, Saved Runs page/API and deployed asset hashes passed.
- Upload and recheck services active; automatic encrypted backup fresh and pruning healthy.
- Real saved drafts rechecked on Oracle's map; small distance differences no longer create mandatory review items. Existing human decisions retained.

## User test / recovery

Refresh and reopen saved Runs; re-upload is unnecessary. Normal results use the 30 m rule; exceptional route errors remain distinct, and a road-length difference over 30 m still needs handling. Automatic checks are not human confirmations.

Database backups remain on the server (7-day retention); no off-site bucket is configured. Recovery identities and field-key copies remain in the private local recovery directory, outside GitHub. If reverting across migration 0002, follow the database restore procedure with the pre-migration backup and matching old code; changing only the code symlink is not a schema rollback.
