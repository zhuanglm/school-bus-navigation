"""Operator commands: python -m backend.manage <command>.

  check            runtime report: SQLite version, journal mode, schema revision, keys
  migrate          backup set first (when a database exists), then alembic upgrade head
  seed             platform organisations, the configured user, vehicle profiles
  genkey N DIR     create field-key-vN (32 random bytes) in DIR, mode 0600
  rotate-keys N    re-encrypt every student blob to key version N
  backup           create an encrypted backup set and prune past retention
  verify-backup SET IDENTITY   decrypt a set in a temp dir and verify it
  recheck-worker   run queued route rechecks until stopped (MAP_DATA_DIR = local road snapshot)
  recheck-once     run queued route rechecks once and exit
  recheck-drafts   queue a recheck for every open draft (after a rule or map change)
  archive-replaced-drafts [--apply]   list (or archive) older drafts left in review next to a newer one
  build-location-library  fill the library from every position a person confirmed, offer it on open
                   drafts as candidates (never confirmed automatically) and queue their rechecks
  import-runs FILE [RUN ...]   save Runs from a structured parse-result JSON (no PDF) as drafts

Configuration (environment, never committed):
  SCHOOL_NAV_DATABASE_URL   sqlite:////var/lib/school-nav/db/nav.sqlite3
  SCHOOL_NAV_STATE_DIR      /var/lib/school-nav (work and status files)
  BACKUP_TARGET             dir:/path   (OCI bucket not configured yet)
  BACKUP_RECIPIENTS         age recipients file (public keys only)
  BACKUP_RETENTION_DAYS     1..14, default 7
"""
import json
import os
from pathlib import Path
import sys

from alembic import command
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory

from .crypto import FieldCipher, generate_key_file
from .db import check_runtime, make_engine, utcnow
from .ops import backup

ROOT = Path(__file__).resolve().parents[1]


def database_url():
    url = os.environ.get('SCHOOL_NAV_DATABASE_URL')
    if not url:
        raise SystemExit('SCHOOL_NAV_DATABASE_URL is not set')
    return url


def db_path(url):
    if not url.startswith('sqlite:///'):
        raise SystemExit('only sqlite URLs are supported')
    return url[len('sqlite:///'):]


def alembic_config(url):
    cfg = Config(str(ROOT / 'alembic.ini'))
    cfg.attributes['url'] = url
    return cfg


def schema_state(engine, url):
    head = ScriptDirectory.from_config(alembic_config(url)).get_current_head()
    with engine.connect() as conn:
        current = MigrationContext.configure(conn).get_current_revision()
    return dict(current=current, head=head, at_head=current == head)


def state_dir():
    return Path(os.environ.get('SCHOOL_NAV_STATE_DIR', '/var/lib/school-nav'))


def run_backup():
    url = database_url()
    days = backup.retention_days(os.environ.get('BACKUP_RETENTION_DAYS'))
    status = state_dir() / 'backup-status.json'
    kind, _, location = os.environ.get('BACKUP_TARGET', '').partition(':')
    try:
        target = backup.make_target(kind, location)
        set_id, manifest = backup.create_backup(db_path(url), state_dir(), target,
                                                os.environ['BACKUP_RECIPIENTS'], days)
        backup.write_status(status, last_success_at=utcnow(), last_set=set_id, target_kind=kind,
                            offsite=False, last_error=None)
    except Exception as exc:
        backup.write_status(status, last_failure_at=utcnow(), last_error=type(exc).__name__ + ':' + str(exc)[:80])
        raise
    try:
        deleted = backup.prune(target, days)
        backup.write_status(status, last_prune_at=utcnow(), prune_ok=True, retention_days=days)
    except Exception as exc:
        backup.write_status(status, prune_ok=False, last_error='prune:' + str(exc)[:80])
        raise
    return dict(set_id=set_id, pruned=len(deleted), alembic_revision=manifest['alembic_revision'])


def queue_all_drafts(engine):
    """Re-run the automatic checks on every draft; human decisions are kept, frozen versions untouched."""
    from sqlalchemy import select
    from .db import write_tx
    from .db.schema import trip_versions
    from .review import queue_recheck
    with write_tx(engine) as conn:
        drafts = conn.execute(select(trip_versions.c.id, trip_versions.c.created_by, trip_versions.c.draft_revision)
                              .where(trip_versions.c.content_state == 'DRAFT', trip_versions.c.archived_at.is_(None))).all()
        for v in drafts:
            queue_recheck(conn, v.created_by, v.id, v.draft_revision, 'rules_changed')
    return len(drafts)


def build_location_library(engine):
    """Library from confirmed positions, then offered on every open draft. Safe to run again."""
    from sqlalchemy import select
    from .db import write_tx
    from .db.schema import trip_versions
    from .location_library import apply, build
    from .review import queue_recheck
    with write_tx(engine) as conn:
        added = build(conn)
        offered = 0
        for v in conn.execute(select(trip_versions.c.id, trip_versions.c.created_by, trip_versions.c.draft_revision)
                              .where(trip_versions.c.content_state == 'DRAFT', trip_versions.c.archived_at.is_(None))).all():
            touched = apply(conn, v.id)
            if touched:
                offered += len(touched)
                queue_recheck(conn, v.created_by, v.id, v.draft_revision, 'location_library', touched)
    return dict(entries_added=added, points_offered=offered)


def import_runs(engine, path, wanted, login=None, cipher=None):
    """Save Runs from a structured parse result (the JSON the upload job returns), not from a PDF.

    For verification and test data on a server: the file is read once and not
    kept; only the chosen Runs enter the database, exactly as a Save from the
    preview would store them. Map candidates are built from MAP_DATA_DIR when
    the file has none, as the upload worker does.
    """
    import copy
    import hashlib
    from .route_pipeline import build_maps, mark_library_choices, preview_inputs
    from .store import save_run
    raw = Path(path).read_bytes()
    result = json.loads(raw)
    login = login or os.environ.get('UPLOAD_USER', 'raymond')
    if not all('map' in r for r in result['runs'] if not r.get('error')):
        # The same pipeline and the same positions (carried, library) as an upload preview.
        context = result.get('upload_context') or {}
        authority, operator = (context.get('authority') or {}).get('code'), (context.get('operator') or {}).get('code')
        positions, choices = preview_inputs(engine, login, authority, operator, result) if authority and operator else ({}, {})
        build_maps(result, positions)
        mark_library_choices(result, choices)
    digest = hashlib.sha256(raw).hexdigest()
    job = dict(owner=login, sha256=digest, size=len(raw), result=result)
    labels = [r.get('run') for r in result['runs']]
    chosen = [labels.index(w) for w in wanted] if wanted else range(len(labels))
    cipher = cipher or FieldCipher.from_directory()
    prefs = result.get('upload_preferences') or {}
    out = []
    for index in chosen:
        receipt = save_run(engine, cipher, login, 'import-' + digest[:32], index, f'import-{digest[:32]}-{index}',
                           dict(body_group=prefs.get('vehicle_body_group', 'UNKNOWN'),
                                wheelchair_accessible=prefs.get('wheelchair_accessible')), copy.deepcopy(job))
        out.append(dict(run=labels[index], version_id=receipt['version_id'], outcome=receipt['outcome']))
    return out


def archive_replaced_drafts(engine, apply=False):
    """Drafts stuck in review next to a newer draft of the same trip and person (before 2026-12-10).

    For each trip and person with more than one open draft, the newest (highest version number) stays in
    review and the others are archived as replaced by it, exactly as a new upload now does. Lists only,
    unless apply is true. Nothing is deleted; frozen versions are never touched.
    """
    from sqlalchemy import select
    from .db import write_tx
    from .db.schema import trip_versions, trips
    from .store import _audit, open_draft
    from .db import utcnow
    out = []
    with write_tx(engine) as conn:
        rows = conn.execute(select(trip_versions.c.id, trip_versions.c.trip_id, trip_versions.c.created_by,
                                   trip_versions.c.version_no, trips.c.full_run)
                            .join(trips, trips.c.id == trip_versions.c.trip_id).where(*open_draft())
                            .order_by(trip_versions.c.version_no)).all()
        groups = {}
        for r in rows:
            groups.setdefault((r.trip_id, r.created_by), []).append(r)
        now = utcnow()
        for drafts in groups.values():
            if len(drafts) < 2:
                continue
            keep = drafts[-1]
            for old in drafts[:-1]:
                out.append(dict(run=old.full_run, archived_version_no=old.version_no, kept_version_no=keep.version_no))
                if apply:
                    conn.execute(trip_versions.update().where(trip_versions.c.id == old.id)
                                 .values(archived_at=now, replaced_by_version_id=keep.id))
                    _audit(conn, old.created_by, 'DRAFT_ARCHIVED', 'trip_version', old.id, old.id, None,
                           replaced_by=keep.id, cleanup=True)
    return dict(applied=apply, drafts=out)


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        print(__doc__)
        return 2
    cmd, args = argv[0], argv[1:]
    if cmd == 'genkey':
        print(generate_key_file(args[1], int(args[0])))
        return 0
    url = database_url()
    engine = make_engine(url)
    if cmd == 'check':
        report = check_runtime(engine)
        report.update(schema=schema_state(engine, url))
        try:
            report['key_versions'] = FieldCipher.from_directory().versions
        except Exception as exc:
            report['key_versions'] = None
            report['key_error'] = str(exc)
        print(json.dumps(report, indent=1))
        return 0 if report['schema']['at_head'] and report['key_versions'] else 1
    if cmd == 'migrate':
        check_runtime(engine)
        if Path(db_path(url)).exists() and schema_state(engine, url)['current'] is not None:
            print(json.dumps(run_backup()))
        command.upgrade(alembic_config(url), 'head')
        return 0
    if cmd == 'seed':
        from .app import DEFAULT_ORG_CONTEXT
        from .db.seed import seed
        org = json.loads(os.environ['ORG_CONTEXT']) if os.environ.get('ORG_CONTEXT') else DEFAULT_ORG_CONTEXT
        seed(engine, org, os.environ.get('UPLOAD_USER', 'raymond'))
        return 0
    if cmd == 'rotate-keys':
        from .db.maintenance import rotate_keys
        cipher = FieldCipher.from_directory(current=int(args[0]))
        print(json.dumps(dict(rows=rotate_keys(engine, cipher, int(args[0])))))
        return 0
    if cmd == 'backup':
        print(json.dumps(run_backup()))
        return 0
    if cmd == 'verify-backup':
        kind, _, location = os.environ.get('BACKUP_TARGET', '').partition(':')
        cipher = None
        try:
            cipher = FieldCipher.from_directory()
        except Exception:
            pass
        print(json.dumps(backup.verify_restore(backup.make_target(kind, location), args[0], args[1],
                                               state_dir(), cipher)))
        return 0
    if cmd == 'build-location-library':
        print(json.dumps(build_location_library(engine)))
        return 0
    if cmd == 'archive-replaced-drafts':
        print(json.dumps(archive_replaced_drafts(engine, apply='--apply' in args), ensure_ascii=False))
        return 0
    if cmd == 'recheck-drafts':
        print(json.dumps(dict(queued=queue_all_drafts(engine))))
        return 0
    if cmd == 'import-runs':
        print(json.dumps(import_runs(engine, args[0], args[1:])))
        return 0
    if cmd in ('recheck-worker', 'recheck-once'):
        from .map_builder import RoadMap
        from .recheck import run_forever, run_once

        def roads():
            folder = os.environ.get('MAP_DATA_DIR')
            if not folder or not Path(folder).is_dir():
                raise FileNotFoundError('MAP_DATA_DIR not configured')
            return RoadMap(folder)
        check_runtime(engine)
        if cmd == 'recheck-once':
            count = 0
            while run_once(engine, roads):
                count += 1
            print(json.dumps(dict(jobs=count)))
            return 0
        run_forever(engine, roads)
        return 0
    print(__doc__)
    return 2


if __name__ == '__main__':
    sys.exit(main())
