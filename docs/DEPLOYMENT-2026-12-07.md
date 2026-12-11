# PR #4 Oracle deployment — 2026-12-07

- PR #4 merged into its base branch `claude/project-thread-y1dpok`.
- Deployed merge commit: `d4071e71674c03ff910d379c4536dd4ad6158028`.
- Upload: https://zlm-oracle.duckdns.org:5050/school-nav/upload/
- Saved Runs: https://zlm-oracle.duckdns.org:5050/school-nav/upload/library
- Existing login and HTTPS retained; no additional public port opened.

## Installed and checked

- Dedicated `schoolnav` service account, read-only code release and map copy.
- SQLite rollback journal database, schema migration and configured user seed.
- Durable recheck worker enabled and running.
- Encrypted backup timer enabled; first backup completed at 17:54 Toronto time.
- Retention is 7 days; backup is on the server, not off-site OCI Object Storage.
- Previous service source/configuration encrypted before deployment; old source and unit snapshots retained for rollback.
- Backup identity and field key recovery copies are stored separately in a private local directory, never in this repository. No private recovery identity is stored on the server.

## Verification

- Oracle isolated suite: **115 passed, 3 skipped**. The three browser flows require Node/Playwright; age backup/restore tests passed on Oracle.
- Public trusted HTTPS, actual login form and secure session cookie passed.
- Authenticated Saved Runs API/page passed; unauthenticated API access rejected.
- Live upload, map, library, version and review assets match the reviewed release.
- Public health reports storage enabled, backup fresh and retention pruning successful.
- No real PDF or student data was uploaded as part of deployment verification; no test Run was inserted into the production database.

## User test

The Saved Runs list starts empty. Previous in-memory previews are not migrated: upload the route book again, save each desired Run, open it from Saved Runs, select/confirm points, handle review items and explicitly approve the whole Run. A point confirmation does not approve a Run. Unresolved route errors remain blocking; distance review is separate.

This deployment verification does not establish that every road or bus restriction is correct, or that the data is approved for driving navigation.
