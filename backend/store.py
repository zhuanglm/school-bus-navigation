"""Per-Run save, reopen and read paths (persistence PR 2).

Everything here takes an actor id resolved from the server session; client
supplied user ids are never trusted. Student data is written only as AES-GCM
ciphertext bound to its row and version, and is read back one stop at a time.
"""
import hashlib
import json
import re

from sqlalchemy import and_, func, or_, select

from .db import new_id, utcnow, write_tx
from .student_view import MET_AT_BUS, PATROL, summary as student_summary
from .db.schema import (areas, audit_log, authority_operators, conflicts, idempotency_records, operators,
                        parse_results, point_candidates, point_decisions, processing_jobs, school_years, schools, source_files,
                        transport_authorities, trip_grants, trip_versions, trips, upload_runs, users,
                        version_dates, version_moves, version_points, version_schools, version_segments,
                        version_run_notes, version_steps, version_stops, version_student_notes, version_students)

ADAPTER, ADAPTER_VERSION = 'voyago', 'v35-dev-1'
BODY_GROUPS = ('MINIVAN', 'MINIBUS', 'BIG_YELLOW', 'UNKNOWN')
# Map statuses that carry a plan candidate, and their candidate source type.
CANDIDATE_SOURCE = {'intersection_candidate': 'INTERSECTION', 'address_candidate': 'ADDRESS',
                    'geocoded_address': 'ADDRESS', 'distance_inferred_candidate': 'ROUTE_BOOK_DISTANCE',
                    'previous_candidate': 'INHERITED', 'school_access_candidate': 'SCHOOL_ACCESS'}


# Conflicts that may be accepted with a written basis instead of being fixed (PRD 7.5).
# Checks not implemented yet are listed truthfully and never settled with text (REVIEW-UX-CORRECTIONS 2.1).
ACCEPTABLE_KINDS = ('DISTANCE_MISMATCH', 'SOURCE_MISMATCH', 'U_TURN')


class StoreError(Exception):
    def __init__(self, code, status=400, **extra):
        super().__init__(code)
        self.code, self.status, self.extra = code, status, extra


# Where something sits in the PDF (pages) and parser diagnostics are not route content: the same Run printed
# in another route book, or parsed by a newer parser, must still count as the same.
_LAYOUT_KEYS = frozenset(('map', 'vehicle', 'status', 'page', 'page_start', 'parser_issue_count', 'checks'))


def _without_layout(value):
    if isinstance(value, dict):
        return {k: _without_layout(v) for k, v in value.items() if k not in _LAYOUT_KEYS}
    if isinstance(value, list):
        return [_without_layout(v) for v in value]
    return value


def source_content_hash(header, run):
    return canonical_hash(dict(header=header, run=_without_layout(run)))


def canonical_hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':')).encode()).hexdigest()


def request_hash(value):
    return canonical_hash(value)


def user_id(conn, login):
    row = conn.execute(select(users.c.id).where(users.c.login == login, users.c.status == 'ACTIVE')).first()
    if not row:
        raise StoreError('unknown_user', 403)
    return row.id


def _normal(text):
    return ' '.join(str(text or '').upper().split())


def _shift(run):
    description = _normal(run.get('description'))
    for shift in ('AM', 'PM'):
        if description.startswith(shift) or f' {shift} ' in f' {description} ':
            return shift
    return 'UNKNOWN'


def _idem(conn, actor, scope, resource, key, req_hash):
    row = conn.execute(select(idempotency_records).where(
        idempotency_records.c.actor_id == actor, idempotency_records.c.scope == scope,
        idempotency_records.c.resource_id == resource, idempotency_records.c.idem_key == key)).first()
    if row is None:
        return None
    if row.request_hash != req_hash:
        raise StoreError('idempotency_key_reused', 422)
    return json.loads(row.response_json)


def _remember(conn, actor, scope, resource, key, req_hash, receipt, status=200):
    conn.execute(idempotency_records.insert().values(
        id=new_id(), actor_id=actor, scope=scope, resource_id=resource, idem_key=key, request_hash=req_hash,
        status_code=status, response_json=json.dumps(receipt), created_at=utcnow()))


def _audit(conn, actor, action, object_type, object_id, version_id=None, operation_id=None, **detail):
    conn.execute(audit_log.insert().values(id=new_id(), at=utcnow(), actor_id=actor, action=action,
                                           object_type=object_type, object_id=object_id, version_id=version_id,
                                           operation_id=operation_id, detail_json=json.dumps(detail)))


# --- Upload snapshot ----------------------------------------------------------

def ensure_upload(conn, cipher, actor, job_id, job):
    """Record the upload once (first Run save): source metadata and per-Run outcomes.

    Neither the PDF nor the whole parse result is stored. The encrypted payload
    keeps only the upload header and context; a Run's route, waypoints and
    students enter the database only when that Run is saved. Unsaved Runs need
    the live job (or a new upload) once the in-memory job expires.
    """
    existing = conn.execute(select(processing_jobs).where(processing_jobs.c.id == job_id)).first()
    if existing:
        if existing.owner_id != actor:
            raise StoreError('not_found', 404)
        return existing.source_file_id
    result = job['result']
    ctx = result['upload_context']
    ao = conn.execute(select(authority_operators.c.id)
                      .join(transport_authorities, transport_authorities.c.id == authority_operators.c.authority_id)
                      .join(operators, operators.c.id == authority_operators.c.operator_id)
                      .where(transport_authorities.c.code == ctx['authority']['code'],
                             operators.c.code == ctx['operator']['code'])).first()
    if not ao:
        raise StoreError('organization_not_configured', 409)
    now = utcnow()
    source = new_id()
    conn.execute(source_files.insert().values(
        id=source, sha256=job['sha256'], size_bytes=job['size'], uploaded_by=actor, uploaded_at=now,
        authority_operator_id=ao.id, disposition='ACCEPTED', temp_state='CLEANED', temp_cleaned_at=now))
    parse = new_id()
    summary = {k: result.get(k) for k in ('header', 'schema_version', 'upload_context', 'upload_preferences')}
    blob, key_version = cipher.encrypt_json(summary, cipher.context('parse_results', 'enc_payload', parse, source))
    conn.execute(parse_results.insert().values(
        id=parse, source_file_id=source, adapter=ADAPTER, adapter_version=ADAPTER_VERSION,
        schema_version=result.get('schema_version', 'unknown'), enc_payload=blob, key_version=key_version,
        validation_json=json.dumps([dict(run=r.get('run'), ok=(r.get('checks') or {}).get('ok'),
                                         status=r.get('status')) for r in result['runs']]), created_at=now))
    conn.execute(processing_jobs.insert().values(
        id=job_id, kind='UPLOAD_PARSE', state='SUCCEEDED', owner_id=actor, source_file_id=source,
        payload_json=json.dumps(dict(parse_result_id=parse)), created_at=now, finished_at=now))
    prefs = result.get('upload_preferences') or {}
    for index, run in enumerate(result['runs']):
        failed = run.get('status') == 'parse_failed'
        ok = (run.get('checks') or {}).get('ok')
        conn.execute(upload_runs.insert().values(
            id=new_id(), source_file_id=source, parse_result_id=parse, processing_job_id=job_id, run_index=index,
            run_label=_normal(run.get('run')) or f'RUN-{index + 1}',
            validation_state='STRUCTURE_FAILED' if failed else ('PASSED' if ok else 'SOURCE_MISMATCH'),
            outcome='PARSE_FAILED' if failed else 'PENDING',
            default_body_group=prefs.get('vehicle_body_group', 'UNKNOWN'),
            default_wheelchair=prefs.get('wheelchair_accessible'), default_source='UPLOAD_FORM', created_at=now))
    _audit(conn, actor, 'UPLOAD_RECORDED', 'source_file', source, runs=len(result['runs']))
    return source


def load_parse(conn, cipher, parse_id):
    row = conn.execute(select(parse_results).where(parse_results.c.id == parse_id)).first()
    return cipher.decrypt_json(row.enc_payload, cipher.context('parse_results', 'enc_payload', row.id,
                                                               row.source_file_id))


# --- Save one Run ---------------------------------------------------------------

def save_run(engine, cipher, actor_login, job_id, run_index, idem_key, choice, job=None, *, compare_only=False):
    # choice['decision']: None the first time; KEEP or UPDATE once the differences were shown (PRD 6.3).
    """Create or restore the actor's draft for one Run. Idempotent per key."""
    body_group, wheelchair = choice.get('body_group'), choice.get('wheelchair_accessible')
    if body_group not in BODY_GROUPS or wheelchair not in (True, False, None):
        raise StoreError('invalid_vehicle')
    if not idem_key or len(idem_key) > 128:
        raise StoreError('idempotency_key_required')
    decision = None if compare_only else choice.get('decision')
    if decision not in (None, 'KEEP', 'UPDATE'):
        raise StoreError('invalid_decision')
    # A choice is bound to the baseline whose differences were shown (PRD 6.6).
    seen = choice.get('baseline_version_id')
    if decision is not None and (not isinstance(seen, str) or not seen or len(seen) > 64):
        raise StoreError('baseline_version_required')
    # Route number typed on the upload page; used only when the PDF gave none (route_source=manual).
    manual_route = choice.get('route')
    if manual_route is not None:
        manual_route = re.sub(r'\s+', '', str(manual_route)).upper()
        if not re.fullmatch(r'[A-Z0-9][A-Z0-9.-]{0,15}', manual_route):
            raise StoreError('invalid_route')
    req = request_hash(dict(job=job_id, run=run_index, body_group=body_group, wheelchair=wheelchair,
                            decision=decision, baseline=seen, compare_only=compare_only, route=manual_route))
    resource = f'{job_id}:{run_index}'
    with write_tx(engine) as conn:
        actor = user_id(conn, actor_login)
        done = _idem(conn, actor, 'save_run', resource, idem_key, req)
        if done is not None:
            return done
        if not conn.execute(select(processing_jobs.c.id).where(processing_jobs.c.id == job_id)).first():
            if job is None or not job.get('result') or job.get('owner') != actor_login:
                raise StoreError('expired', 410)
        if job is not None and job.get('owner') not in (None, actor_login):
            raise StoreError('not_found', 404)
        ensure_upload(conn, cipher, actor, job_id, job or {})
        run_row = conn.execute(select(upload_runs).where(upload_runs.c.processing_job_id == job_id,
                                                         upload_runs.c.run_index == run_index)).first()
        if run_row is None:
            raise StoreError('run_not_found', 404)
        if run_row.outcome == 'PARSE_FAILED':
            raise StoreError('run_parse_failed', 422)
        live = (job or {}).get('result') if job and job.get('owner') == actor_login else None
        receipt = _save_run_locked(conn, cipher, actor, run_row, body_group, wheelchair, idem_key,
                                   live['runs'][run_index] if live else None, decision, seen, compare_only,
                                   manual_route)
        _remember(conn, actor, 'save_run', resource, idem_key, req, receipt)
        return receipt


def _save_run_locked(conn, cipher, actor, run_row, body_group, wheelchair, operation, run=None, decision=None,
                     seen=None, compare_only=False, manual_route=None):
    # Restore: the same upload Run already has this actor's open draft.
    if run_row.workspace_version_id:
        draft = conn.execute(select(trip_versions).where(trip_versions.c.id == run_row.workspace_version_id)).first()
        if draft and draft.created_by == actor and draft.content_state == 'DRAFT' and draft.archived_at is None:
            return _receipt(conn, draft, run_row, 'RESTORED')
    if run is None:  # the Run itself was never stored: it lives only in the live upload job
        raise StoreError('expired', 410)
    parsed = load_parse(conn, cipher, run_row.parse_result_id)
    header = parsed.get('header') or {}
    if not header.get('route'):
        # Never file a Run under an UNKNOWN route: the person names it on the upload page.
        if not manual_route:
            raise StoreError('route_required', 422)
        header = dict(header, route=manual_route, route_source='manual')
    source = conn.execute(select(source_files).where(source_files.c.id == run_row.source_file_id)).first()
    ao = source.authority_operator_id
    authority = conn.execute(select(authority_operators.c.authority_id).where(authority_operators.c.id == ao)).scalar()
    # School year: the open configured year; exact dates and inference
    # confirmation stay open (PRD 2.6 / 15 item 3).
    year = conn.execute(select(school_years.c.id).where(school_years.c.status == 'ACTIVE')
                        .order_by(school_years.c.code.desc())).first()
    if not year:
        raise StoreError('school_year_not_configured', 409)
    area = conn.execute(select(areas.c.id).where(areas.c.authority_id == authority, areas.c.is_unassigned.is_(True))).scalar()
    identity = dict(authority_operator_id=ao, school_year_id=year.id, area_id=area,
                    main_route=_normal(header.get('route')) or 'UNKNOWN', full_run=_normal(run.get('run')),
                    shift=_shift(run))
    trip = conn.execute(select(trips.c.id).filter_by(**identity)).first()
    trip_id = trip.id if trip else new_id()
    if not trip:
        conn.execute(trips.insert().values(id=trip_id, created_by=actor, created_at=utcnow(), **identity))
    source_hash = source_content_hash(header, run)
    # Same source content as one of this actor's open drafts: restore it rather
    # than creating a second draft that would ignore saved calibration.
    same = conn.execute(select(trip_versions).where(
        trip_versions.c.trip_id == trip_id, trip_versions.c.source_semantic_hash == source_hash,
        trip_versions.c.created_by == actor, *open_draft())).first()
    _grant(conn, actor, trip_id, year.id, run_row.id, run)
    if same:
        conn.execute(upload_runs.update().where(upload_runs.c.id == run_row.id)
                     .values(workspace_version_id=same.id, outcome='DRAFT'))
        return _receipt(conn, same, run_row, 'RESTORED')
    # Same content as the version in use or an approved one waiting for its date: reuse it. A PDF cannot tell
    # whether it is older or newer, so matching a superseded or withdrawn version is never reused: the upload is
    # compared with the current baseline below and the person chooses; the match is shown as a fact only.
    frozen = conn.execute(select(trip_versions).where(
        trip_versions.c.trip_id == trip_id, trip_versions.c.source_semantic_hash == source_hash,
        trip_versions.c.content_state == 'FROZEN',
        trip_versions.c.lifecycle_state.in_(('ACTIVE', 'PENDING_EFFECTIVE')))).first()
    if frozen:
        # Calibrated frozen result already exists: reuse, never overwrite it.
        conn.execute(upload_runs.update().where(upload_runs.c.id == run_row.id)
                     .values(resolved_version_id=frozen.id, outcome='REUSED'))
        return _receipt(conn, frozen, run_row, 'REUSED_FROZEN')
    # Update of an existing route (PRD 6.0 / 6.3): list the differences first; nothing is created until the
    # person keeps the baseline or updates it with this upload. Baseline, in order: the version in use; else an
    # approved version waiting for its date; else this person's own latest draft. Other people's unpublished
    # drafts are never a baseline and never shown.
    active = conn.execute(select(trip_versions).where(trip_versions.c.trip_id == trip_id,
                                                      trip_versions.c.lifecycle_state == 'ACTIVE')).first()
    baseline, kind = active, 'ACTIVE'
    if baseline is None:
        baseline, kind = conn.execute(select(trip_versions).where(
            trip_versions.c.trip_id == trip_id, trip_versions.c.lifecycle_state == 'PENDING_EFFECTIVE')
            .order_by(trip_versions.c.version_no.desc())).first(), 'PENDING_EFFECTIVE'
    if baseline is None:
        baseline, kind = conn.execute(select(trip_versions).where(
            trip_versions.c.trip_id == trip_id, trip_versions.c.created_by == actor,
            *open_draft()).order_by(trip_versions.c.version_no.desc())).first(), 'OWN_DRAFT'
    pairs = []
    if decision is not None and seen != (baseline.id if baseline is not None else None):
        # The baseline changed after the differences were shown (someone published, or the draft went away):
        # never act on a version the person has not seen. Show the current differences and ask again.
        differences = None
        if baseline is not None:
            from .run_diff import diff as run_diff
            differences = run_diff(conn, baseline, json.loads(baseline.header_json or '{}'), run, cipher)[0]
            differences.update(baseline=kind, baseline_version_id=baseline.id)
        return dict(outcome='NEEDS_DECISION', baseline_changed=True, upload_run_id=run_row.id,
                    run_index=run_row.run_index, trip_id=trip_id, version_id=None, differences=differences)
    if baseline is not None:
        from .run_diff import diff as run_diff
        differences, pairs = run_diff(conn, baseline, json.loads(baseline.header_json or '{}'), run, cipher)
        differences.update(baseline=kind, baseline_version_id=baseline.id)
        earlier = conn.execute(select(trip_versions.c.version_no, trip_versions.c.lifecycle_state).where(
            trip_versions.c.trip_id == trip_id, trip_versions.c.source_semantic_hash == source_hash,
            trip_versions.c.content_state == 'FROZEN', trip_versions.c.id != baseline.id)
            .order_by(trip_versions.c.version_no.desc())).first()
        if earlier:  # a fact to help the choice, not a judgement that the PDF is old
            differences['same_as'] = dict(version_no=earlier.version_no, lifecycle_state=earlier.lifecycle_state)
        if decision is None:
            return dict(outcome='NEEDS_DECISION', upload_run_id=run_row.id, run_index=run_row.run_index,
                        trip_id=trip_id, version_id=None, differences=differences)
        if decision == 'KEEP':
            _audit(conn, actor, 'UPDATE_DECLINED', 'trip_version', baseline.id, baseline.id, operation,
                   upload_run=run_row.id, baseline=kind)
            if kind == 'OWN_DRAFT':  # keep working on the earlier draft
                conn.execute(upload_runs.update().where(upload_runs.c.id == run_row.id)
                             .values(workspace_version_id=baseline.id, outcome='DRAFT'))
                return _receipt(conn, baseline, run_row, 'KEPT')
            conn.execute(upload_runs.update().where(upload_runs.c.id == run_row.id)
                         .values(resolved_version_id=baseline.id, outcome='REUSED'))
            return _receipt(conn, baseline, run_row, 'KEPT')
    if compare_only:
        # The upload may register metadata and access, but never stores Run content or creates a draft.
        return dict(outcome='NEW', upload_run_id=run_row.id, run_index=run_row.run_index,
                    trip_id=trip_id, version_id=None)
    version_no = (conn.execute(select(func.max(trip_versions.c.version_no))
                               .where(trip_versions.c.trip_id == trip_id)).scalar() or 0) + 1
    base = conn.execute(select(trip_versions.c.id).where(trip_versions.c.trip_id == trip_id,
                                                         trip_versions.c.lifecycle_state == 'ACTIVE')).scalar()
    version = new_id()
    now = utcnow()
    head = {k: run.get(k) for k in ('description', 'frequency', 'h_riders', 'h_stops', 'h_start', 'h_end',
                                    'h_minutes', 'h_distance', 'schools', 'page_start')}
    head.update(route=header.get('route'), route_source=header.get('route_source'), vehicle_raw=header.get('vehicle'), capacity_raw=header.get('capacity'),
                operator_raw=header.get('operator'), checks=run.get('checks'))
    conn.execute(trip_versions.insert().values(
        id=version, trip_id=trip_id, version_no=version_no, upload_run_id=run_row.id,
        parse_result_id=run_row.parse_result_id, base_version_id=base, source_semantic_hash=source_hash,
        format_version=parsed.get('schema_version', 'unknown'), header_json=json.dumps(head, ensure_ascii=False),
        body_group_pdf_raw=header.get('vehicle'), body_group_confirmed=body_group, wheelchair_confirmed=wheelchair,
        vehicle_basis='upload_form_default' if (body_group, wheelchair) == (run_row.default_body_group,
                                                                           run_row.default_wheelchair)
        else 'user_confirmed_per_run', created_by=actor, created_at=now, saved_by=actor, saved_at=now))
    _write_content(conn, cipher, version, authority, run, parsed)
    _archive_replaced(conn, actor, trip_id, version, operation)
    if pairs:
        _carry_unchanged(conn, version, baseline, pairs)
    from .location_library import apply as offer_library  # library first: shown before map and inference
    offer_library(conn, version)
    conn.execute(upload_runs.update().where(upload_runs.c.id == run_row.id)
                 .values(workspace_version_id=version, outcome='DRAFT'))
    _audit(conn, actor, 'DRAFT_SAVED', 'trip_version', version, version, operation, upload_run=run_row.id)
    draft = conn.execute(select(trip_versions).where(trip_versions.c.id == version)).first()
    from .review import queue_recheck  # local: review depends on this module
    queue_recheck(conn, actor, version, draft.draft_revision, 'saved')  # automatic checks start at once
    return _receipt(conn, draft, run_row, 'CREATED')


def preview_baseline(conn, actor_login, authority_operator_id, header, run):
    """Read-only: the version a save of this Run would be compared with, if the person may read it.

    Same trip identity and baseline order as _save_run_locked (in use, else approved and waiting, else the
    person's own latest draft). Writes nothing; used by the upload preview (route_pipeline).
    """
    actor = conn.execute(select(users.c.id).where(users.c.login == actor_login, users.c.status == 'ACTIVE')).scalar()
    year = conn.execute(select(school_years.c.id).where(school_years.c.status == 'ACTIVE')
                        .order_by(school_years.c.code.desc())).first()
    authority = conn.execute(select(authority_operators.c.authority_id)
                             .where(authority_operators.c.id == authority_operator_id)).scalar()
    if actor is None or year is None or authority is None:
        return None
    area = conn.execute(select(areas.c.id).where(areas.c.authority_id == authority, areas.c.is_unassigned.is_(True))).scalar()
    trip = conn.execute(select(trips.c.id).filter_by(
        authority_operator_id=authority_operator_id, school_year_id=year.id, area_id=area,
        main_route=_normal((header or {}).get('route')) or 'UNKNOWN', full_run=_normal(run.get('run')),
        shift=_shift(run))).scalar()
    if trip is None:
        return None
    for where in ((trip_versions.c.lifecycle_state == 'ACTIVE',),
                  (trip_versions.c.lifecycle_state == 'PENDING_EFFECTIVE',),
                  (trip_versions.c.created_by == actor, *open_draft())):
        baseline = conn.execute(select(trip_versions).where(trip_versions.c.trip_id == trip, *where)
                                .order_by(trip_versions.c.version_no.desc())).first()
        if baseline is not None:
            try:
                _readable(conn, actor, baseline.id)
            except StoreError:
                return None
            return baseline
    return None


CARRIED = 'unchanged_from_active'


def _carry_unchanged(conn, version, active, pairs):
    """Unchanged stops keep the position a person confirmed in the version in use, as their only candidate.

    Unchanged = same name and corner, same time and students, same roads before and after. The automatic
    check finds it normal; it is never written as a new human confirmation.
    """
    new_points = {r.stop_seq: r for r in conn.execute(
        select(version_points.c.id, version_points.c.step_seq, version_points.c.location_state,
               version_stops.c.stop_seq).join(version_stops, version_stops.c.id == version_points.c.stop_id)
        .where(version_points.c.version_id == version))}
    now = utcnow()
    for old, new, unchanged in pairs:
        point, target = old.get('point'), new_points.get(new['seq'])
        if not unchanged or point is None or target is None or point.location_state != 'CONFIRMED' \
                or point.selected_lon is None:
            continue
        conn.execute(point_candidates.insert().values(
            id=new_id(), version_id=version, point_id=target.id, lon=point.selected_lon, lat=point.selected_lat,
            source_type='INHERITED', label=f'v{active.version_no}', source_step_seq=target.step_seq,
            evidence_json=json.dumps(dict(origin=CARRIED, base_version_id=active.id, base_point_id=point.id)),
            inherited_decision_id=point.current_decision_id, input_revision=1, created_at=now))
        if target.location_state == 'UNLOCATED':
            conn.execute(version_points.update().where(version_points.c.id == target.id)
                         .values(location_state='HAS_CANDIDATES'))


def _grant(conn, actor, trip_id, year, upload_run, run):
    """Upload grant: only after this file's parse and organisation check passed."""
    exists = conn.execute(select(trip_grants.c.id).where(
        trip_grants.c.user_id == actor, trip_grants.c.trip_id == trip_id,
        trip_grants.c.source_upload_run_id == upload_run)).first()
    if not exists:
        conn.execute(trip_grants.insert().values(
            id=new_id(), user_id=actor, trip_id=trip_id, school_year_id=year, source_type='UPLOAD',
            source_upload_run_id=upload_run, basis_json=json.dumps(dict(parse='structure_ok',
                                                                       organisation='operator_checked',
                                                                       numeric_checks_ok=(run.get('checks') or {}).get('ok'))),
            valid_from=utcnow(), created_at=utcnow()))


def _receipt(conn, version, run_row, outcome):
    points = conn.execute(select(func.count()).select_from(version_points)
                          .where(version_points.c.version_id == version.id)).scalar()
    return dict(outcome=outcome, upload_run_id=run_row.id, run_index=run_row.run_index, version_id=version.id,
                trip_id=version.trip_id, content_state=version.content_state,
                lifecycle_state=version.lifecycle_state, draft_revision=version.draft_revision,
                saved_at=version.saved_at or version.created_at, points=points)


def _write_content(conn, cipher, version, authority, run, parsed):
    stop_ids, move_ids, school_ids = {}, {}, {}
    _write_run_notes(conn, cipher, version, run.get('comments'))

    def school(code):
        code = _normal(code)
        if not code:
            return None
        if code not in school_ids:
            row = conn.execute(select(schools.c.id).where(schools.c.authority_id == authority,
                                                          schools.c.code == code)).first()
            school_ids[code] = row.id if row else new_id()
            if not row:
                conn.execute(schools.insert().values(id=school_ids[code], authority_id=authority, code=code,
                                                     created_at=utcnow()))
            conn.execute(version_schools.insert().values(version_id=version, school_id=school_ids[code]))
        return school_ids[code]

    for match in re.findall(r'\(([A-Z0-9]+)\)', run.get('schools') or ''):
        school(match)
    by_seq = {s['seq']: s for s in run['stops']}
    for step in run['steps']:
        sid = new_id()
        kind = 'STOP' if step['kind'] == 'stop' else 'MOVE'
        conn.execute(version_steps.insert().values(id=sid, version_id=version, step_seq=step['step_seq'], kind=kind,
                                                   source_page=step.get('page')))
        if kind == 'STOP':
            stop = by_seq[step['seq']]
            stop_ids[stop['seq']] = new_id()
            conn.execute(version_stops.insert().values(
                id=stop_ids[stop['seq']], version_id=version, step_id=sid, stop_seq=stop['seq'],
                planned_time_raw=stop.get('time'), name_raw=stop.get('raw') or stop.get('name') or '?',
                base_name=stop.get('name'), corner=stop.get('intersection_qualifier'),
                crossing=bool(stop.get('crossing')), rider_count=stop.get('load'), source_page=stop.get('page')))
        else:
            before, after = step.get('between_stops') or [None, None]
            move_ids[step['step_seq']] = new_id()
            conn.execute(version_moves.insert().values(
                id=move_ids[step['step_seq']], version_id=version, step_id=sid, prev_stop_seq=before,
                next_stop_seq=after, time_raw=step.get('time'), action_raw=step.get('action') or '?',
                action=_normal(step.get('action')) or 'UNKNOWN', road_raw=step.get('road'), direction=step.get('dir'),
                distance_raw=step.get('dist'), distance_m=step.get('dist_m'), source_page=step.get('page')))
    point_ids = {}
    for step in run['steps']:
        if step['kind'] != 'stop':
            continue
        stop = by_seq[step['seq']]
        point_ids[stop['seq']] = _write_point(conn, version, stop, stop_ids[stop['seq']], step['step_seq'])
    segments = {(s.get('from_stop'), s.get('to_stop')): s for s in (run.get('map') or {}).get('segments', [])}
    steps_of = {s['seq']: s['step_seq'] for s in run['steps'] if s['kind'] == 'stop'}
    ordered = [s['seq'] for s in run['steps'] if s['kind'] == 'stop']
    for left, right in zip(ordered, ordered[1:]):
        seg = segments.get((left, right), {})
        conn.execute(version_segments.insert().values(
            id=new_id(), version_id=version, from_point_id=point_ids[left], to_point_id=point_ids[right],
            step_from=steps_of[left], step_to=steps_of[right],
            edges_json=json.dumps(dict(road_sequence=seg.get('road_sequence'), status=seg.get('status'),
                                       distance_m=seg.get('distance_m'), turns_verified=False)),
            geometry_json=json.dumps(seg.get('coordinates')) if seg.get('coordinates') else None,
            check_state='NOT_CHECKED'))
    if not (run.get('checks') or {}).get('ok', False):
        _conflict(conn, version, 'VERSION', version, 'SOURCE_MISMATCH',
                  issues=len((run.get('checks') or {}).get('issues', [])))
    for i, raw in enumerate(parsed.get('generated') or []):
        conn.execute(version_dates.insert().values(id=new_id(), version_id=version, kind='PDF_GENERATED',
                                                   raw_text=raw, normalized=raw, state='PARSED'))
    for stop in run['stops']:
        for seq, student in enumerate(stop.get('students') or [], 1):
            _write_student(conn, cipher, version, stop_ids[stop['seq']], seq, student, school(student.get('school')))


def _conflict(conn, version, object_type, object_id, kind, blocking=True, **detail):
    conn.execute(conflicts.insert().values(id=new_id(), version_id=version, object_type=object_type,
                                           object_id=object_id, kind=kind, blocking=blocking,
                                           detail_json=json.dumps(detail), input_revision=1, created_at=utcnow()))


def _write_point(conn, version, stop, stop_id, step_seq):
    location = stop.get('map') or {}
    if location.get('status') == 'fixed_position':
        # A carried or library position is offered again on save (_carry_unchanged, location_library.apply)
        # with its own evidence; the map's own result is kept as this Run's candidate.
        location = location.get('original_location') or {}
    point = new_id()
    conn.execute(version_points.insert().values(
        id=point, version_id=version, point_role='STOP', stop_id=stop_id, step_seq=step_seq,
        display_label=str(stop['seq']), location_state='UNLOCATED', updated_at=utcnow()))
    plan, labels = [], 'abcdefghijklmnopqrstuvwxyz'
    status = location.get('status')
    evidence = {k: location.get(k) for k in ('status', 'reason', 'basis', 'algorithm_version', 'location_comparison',
                                             'review_required', 'not_independent_validation', 'same_place_as')
                if k in location}
    inference = location.get('inference') or {}
    if inference.get('anchor_stop') is not None:
        # Dependency for rechecks: this candidate was derived from another stop's position.
        evidence.update(anchor_stop=inference['anchor_stop'], backwards=inference.get('backwards'))
    if location.get('coordinates') and status in CANDIDATE_SOURCE:
        plan.append((location['coordinates'], CANDIDATE_SOURCE[status]))
    for coords in location.get('candidates') or []:
        if isinstance(coords, dict):
            coords = coords.get('coordinates')
        if coords:
            plan.append((coords, 'INTERSECTION' if location.get('reason') == 'multiple_intersections'
                         else 'ROUTE_BOOK_DISTANCE'))
    for i, (coords, source) in enumerate(plan):
        conn.execute(point_candidates.insert().values(
            id=new_id(), version_id=version, point_id=point, lon=coords[0], lat=coords[1], source_type=source,
            label=f"{stop['seq']}{labels[i]}" if len(plan) > 1 else str(stop['seq']), source_step_seq=step_seq,
            evidence_json=json.dumps(evidence), algorithm_version=location.get('algorithm_version'),
            input_revision=1, created_at=utcnow()))
    reference = location.get('reference_coordinates') or (location.get('location_comparison') or {}).get('reference_coordinates')
    if reference:
        conn.execute(point_candidates.insert().values(
            id=new_id(), version_id=version, point_id=point, lon=reference[0], lat=reference[1],
            source_type='MAP_REFERENCE', reference_only=True, label='ref', source_step_seq=step_seq,
            evidence_json=json.dumps(evidence), input_revision=1, created_at=utcnow()))
    if plan:
        # Candidates are never pre-confirmed: the user confirms each point (PR 3).
        conn.execute(version_points.update().where(version_points.c.id == point).values(location_state='HAS_CANDIDATES'))
    if len(plan) > 1:
        _conflict(conn, version, 'POINT', point, 'MULTI_CANDIDATE', candidates=len(plan))
    if not plan:
        _conflict(conn, version, 'POINT', point, 'UNLOCATED', reason=location.get('reason') or status,
                  **({'roads': location['roads']} if location.get('roads') else {}),
                  **({'inference_error': location['inference_error']} if location.get('inference_error') else {}))
    return point


def _write_student(conn, cipher, version, stop_id, seq, student, school_id):
    sid = new_id()
    flags = student.get('flags') or []
    payload = dict(name=student.get('name'))
    blob, kv = cipher.encrypt_json(payload, cipher.context('version_students', 'enc_payload', sid, version))
    conn.execute(version_students.insert().values(
        id=sid, version_id=version, stop_id=stop_id, seq=seq, enc_payload=blob, key_version=kv, school_id=school_id,
        # The parser writes met_at_bus / bus_patroller; '*' / '^' are the printed marks.
        grade=student.get('grade'), curbside=any(f in MET_AT_BUS for f in flags),
        patrol=any(f in PATROL for f in flags)))
    notes = student.get('notes') or []
    if notes:
        nid = new_id()
        note_blob, nkv = cipher.encrypt_json(dict(notes=notes, note_types=student.get('note_types') or [],
                                                  date_mentions=student.get('date_mentions') or []),
                                             cipher.context('version_student_notes', 'enc_note', nid, version))
        types = set(student.get('note_types') or [])
        category = 'MEDICAL' if 'medical' in types else 'RIDE_CHANGE' if types & {'ride_change', 'transfer'} \
            else 'DATE' if student.get('date_mentions') else 'OTHER'
        conn.execute(version_student_notes.insert().values(id=nid, version_id=version, student_id=sid,
                                                           enc_note=note_blob, key_version=nkv,
                                                           suggested_category=category))


def _write_run_notes(conn, cipher, version, comments):
    """Run-level comments (BusPlanner "Comment 1"): free text that may name a student, so encrypted (PRD 11)."""
    if not comments:
        return
    nid = new_id()
    blob, kv = cipher.encrypt_json(dict(comments=list(comments)),
                                   cipher.context('version_run_notes', 'enc_note', nid, version))
    conn.execute(version_run_notes.insert().values(id=nid, version_id=version, enc_note=blob, key_version=kv))


def run_notes(conn, cipher, version_id):
    row = conn.execute(select(version_run_notes).where(version_run_notes.c.version_id == version_id)).first()
    if row is None:
        return []
    return cipher.decrypt_json(row.enc_note, cipher.context('version_run_notes', 'enc_note', row.id,
                                                            version_id)).get('comments') or []


# --- Authorisation and reads ------------------------------------------------------

def _readable(conn, actor, version_id):
    """Own draft, or a frozen version of a trip with a valid grant."""
    row = conn.execute(select(trip_versions).where(trip_versions.c.id == version_id)).first()
    if row is None:
        raise StoreError('not_found', 404)
    if row.content_state == 'DRAFT':
        if row.created_by != actor:
            raise StoreError('not_found', 404)
        return row
    granted = conn.execute(select(trip_grants.c.id).where(
        trip_grants.c.user_id == actor, trip_grants.c.trip_id == row.trip_id, trip_grants.c.revoked_at.is_(None),
        or_(trip_grants.c.valid_until.is_(None), trip_grants.c.valid_until > utcnow()))).first()
    if not granted:
        raise StoreError('not_found', 404)
    return row


def library(engine, actor_login):
    """Runs the actor can access: one card per trip identity, no student data."""
    with engine.connect() as conn:
        actor = user_id(conn, actor_login)
        granted = select(trip_grants.c.trip_id).where(trip_grants.c.user_id == actor,
                                                      trip_grants.c.revoked_at.is_(None))
        own = select(trip_versions.c.trip_id).where(trip_versions.c.created_by == actor, *open_draft())
        trip_rows = conn.execute(select(trips, transport_authorities.c.code.label('authority'),
                                        operators.c.code.label('operator'), school_years.c.code.label('school_year'))
                                 .join(authority_operators, authority_operators.c.id == trips.c.authority_operator_id)
                                 .join(transport_authorities, transport_authorities.c.id == authority_operators.c.authority_id)
                                 .join(operators, operators.c.id == authority_operators.c.operator_id)
                                 .join(school_years, school_years.c.id == trips.c.school_year_id)
                                 .where(trips.c.id.in_(granted.union(own)))).all()
        cards = []
        for t in trip_rows:
            versions = conn.execute(select(trip_versions).where(
                trip_versions.c.trip_id == t.id,
                or_(trip_versions.c.content_state == 'FROZEN',
                    and_(trip_versions.c.created_by == actor, trip_versions.c.content_state == 'DRAFT')))
                .order_by(trip_versions.c.version_no)).all()
            if not any(v.content_state == 'FROZEN' or v.archived_at is None for v in versions):
                continue   # only replaced drafts left: nothing to review or use
            school_codes = sorted({r.code for r in conn.execute(
                select(schools.c.code).join(version_schools, version_schools.c.school_id == schools.c.id)
                .where(version_schools.c.version_id.in_([v.id for v in versions])))})
            card = dict(trip_id=t.id, run=t.full_run, main_route=t.main_route, shift=t.shift, authority=t.authority,
                        operator=t.operator, school_year=t.school_year, schools=school_codes,
                        active=None, pending=[], drafts=[], archived=[])
            for v in versions:
                summary = _version_summary(conn, v)
                if v.content_state == 'DRAFT' and v.archived_at is not None:
                    card['archived'].append(dict(summary, archived_at=v.archived_at,
                                                 replaced_by_version_id=v.replaced_by_version_id))  # history only
                elif v.content_state == 'DRAFT':
                    card['drafts'].append(summary)
                elif v.lifecycle_state == 'ACTIVE':
                    card['active'] = summary
                elif v.lifecycle_state == 'PENDING_EFFECTIVE':
                    card['pending'].append(summary)
            card['last_saved_at'] = max((v.saved_at or v.created_at) for v in versions)
            cards.append(card)
        cards.sort(key=lambda c: c['last_saved_at'], reverse=True)
        return cards


def _version_summary(conn, v):
    total = conn.execute(select(func.count()).select_from(version_points)
                         .where(version_points.c.version_id == v.id)).scalar()
    confirmed = conn.execute(select(func.count()).select_from(version_points).where(
        version_points.c.version_id == v.id, version_points.c.location_state == 'CONFIRMED')).scalar()
    from .recheck import point_hashes  # local: recheck depends on this module
    hashes = point_hashes(conn, v) if v.content_state == 'DRAFT' else {}
    automatic = sum(1 for p in conn.execute(select(version_points.c.id, version_points.c.auto_input_hash).where(
        version_points.c.version_id == v.id, version_points.c.location_state != 'CONFIRMED',
        version_points.c.selected_lon.is_(None), version_points.c.auto_state == 'NORMAL'))
        if p.auto_input_hash is not None and p.auto_input_hash == hashes.get(p.id))
    open_blocking = conn.execute(select(func.count()).select_from(conflicts).where(
        conflicts.c.version_id == v.id, conflicts.c.state == 'OPEN', conflicts.c.blocking.is_(True))).scalar()
    return dict(version_id=v.id, version_no=v.version_no, content_state=v.content_state,
                lifecycle_state=v.lifecycle_state, draft_revision=v.draft_revision,
                body_group=v.body_group_confirmed, wheelchair=v.wheelchair_confirmed,
                effective_from=v.effective_from, saved_at=v.saved_at or v.created_at,
                points_total=total, points_confirmed=confirmed, points_automatic=automatic,
                points_resolved=confirmed + automatic, open_blocking_issues=open_blocking)


def _library_evidence(c):
    """Where a library position came from: when it was confirmed and whether the bus arrived the same way."""
    from .location_library import is_library
    if not is_library(c):
        return None
    e = json.loads(c.evidence_json or '{}')
    return dict(confirmed_at=e.get('confirmed_at'), approach_dir=e.get('approach_dir'),
                same_direction=e.get('same_direction'))


def open_draft():
    """Where-clause parts of a draft still in review (not replaced by a newer upload)."""
    return (trip_versions.c.content_state == 'DRAFT', trip_versions.c.archived_at.is_(None))


def _archive_replaced(conn, actor, trip_id, version, operation=None):
    """A new draft from an upload replaces this person's other open drafts of the same trip.

    They leave review and are kept as history (archived_at, replaced_by_version_id); nothing is deleted.
    A version in use or approved and waiting stays as it is until the new draft is approved (approval.py).
    """
    now = utcnow()
    for old in conn.execute(select(trip_versions.c.id).where(
            trip_versions.c.trip_id == trip_id, trip_versions.c.created_by == actor,
            trip_versions.c.id != version, *open_draft())).all():
        conn.execute(trip_versions.update().where(trip_versions.c.id == old.id)
                     .values(archived_at=now, replaced_by_version_id=version))
        _audit(conn, actor, 'DRAFT_ARCHIVED', 'trip_version', old.id, old.id, operation, replaced_by=version)
    return now


def _point_review(p, v, current_hash):
    """What a point needs from a person, from the server's own records; automatic and human results stay apart."""
    detail = json.loads(p.auto_detail_json) if p.auto_detail_json else None
    current = p.auto_input_hash is not None and p.auto_input_hash == current_hash
    updating = False
    if p.location_state == 'CONFIRMED':
        state = 'CONFIRMED'                      # a person confirmed it
    elif v.content_state != 'DRAFT':
        state = 'AUTO_NORMAL' if p.auto_state == 'NORMAL' else 'NEEDS_REVIEW'
    elif p.selected_lon is not None:
        state = 'NEEDS_REVIEW'                   # a person started another choice: finish it
    elif p.auto_state is None:
        state = 'NOT_CHECKED'                    # never checked yet
    elif not current:
        # Being checked again: keep showing the last result, marked as updating, so nothing disappears.
        state, updating = {'NORMAL': 'AUTO_NORMAL'}.get(p.auto_state, 'NEEDS_REVIEW'), True
    else:
        state = {'NORMAL': 'AUTO_NORMAL'}.get(p.auto_state, 'NEEDS_REVIEW')
    return dict(state=state, updating=updating, auto_state=p.auto_state, auto=detail, auto_current=current,
                auto_rule=p.auto_rule,
                checked_at=p.auto_checked_at)


_REASON_PATTERNS = (
    (r'unresolved parser issues: (\d+)', 'parser_issues', ('count',)),
    (r'stop seq not contiguous: (.*)', 'stop_seq', ('seqs',)),
    (r'header Stops (\d+) != parsed (\d+)', 'header_stops', ('header', 'parsed')),
    (r'school stop #(\d+) load (\S+) != Riders (\d+)', 'school_load', ('stop', 'load', 'riders')),
    (r'school stops load (\d+) != Riders (\d+)', 'school_loads', ('load', 'riders')),
    (r'sum home-stop loads (\d+) != Riders (\d+)', 'home_loads', ('sum', 'riders')),
    (r'student rows (\d+) != Riders (\d+)', 'student_rows', ('rows', 'riders')),
    (r'stop #(\d+) load (\S+) != (\d+) student rows', 'stop_load', ('stop', 'load', 'rows')),
    (r'sum segment dist (\S+) km vs header (\S+) km', 'distance_sum', ('sum_km', 'header_km')),
    (r'times not monotonic', 'times_order', ()),
    (r'first time != header start', 'first_time', ()),
    (r'last time != header end', 'last_time', ()),
    (r'step (\d+): unknown action', 'unknown_action', ('step',)),
    (r'step (\d+): bad dir', 'bad_dir', ('step',)),
    (r'step (\d+): bad distance', 'bad_distance', ('step',)),
    (r'step (\d+): Continue on a different road than previous step', 'continue_road', ('step',)),
)


def source_reasons(head, steps):
    """Each route-book inconsistency the parse check found, with the values a person needs to see it.

    The check stores fixed-form messages (counts, numbers and step numbers only). Values shown here come
    from the Run header and the route-book steps (times, action, direction, distance, road): never student data.
    """
    issues = (head.get('checks') or {}).get('issues') or []
    by_seq = {st['step_seq']: st for st in steps}
    times = [st['time'] for st in steps if st.get('time')]
    out = []
    for text in issues:
        for pattern, code, names in _REASON_PATTERNS:
            m = re.fullmatch(pattern, text)
            if not m:
                continue
            item = dict(code=code, **dict(zip(names, m.groups())))
            if code == 'first_time':
                item.update(header=head.get('h_start'), row=times[0] if times else None)
            elif code == 'last_time':
                item.update(header=head.get('h_end'), row=times[-1] if times else None)
            elif 'step' in item:
                st = by_seq.get(int(item['step'])) or {}
                item.update({k: st.get(k) for k in ('time', 'action', 'road', 'dir', 'dist')})
            out.append(item)
            break
        else:
            out.append(dict(code='other', text=text))
    return out


def version_view(engine, actor_login, version_id):
    """Route data for the map in the preview's run shape. Never student data."""
    with engine.connect() as conn:
        actor = user_id(conn, actor_login)
        v = _readable(conn, actor, version_id)
        trip = conn.execute(select(trips).where(trips.c.id == v.trip_id)).first()
        head = json.loads(v.header_json)
        stops = conn.execute(select(version_stops).where(version_stops.c.version_id == v.id)
                             .order_by(version_stops.c.stop_seq)).all()
        steps = conn.execute(select(version_steps).where(version_steps.c.version_id == v.id)
                             .order_by(version_steps.c.step_seq)).all()
        moves = {m.step_id: m for m in conn.execute(select(version_moves).where(version_moves.c.version_id == v.id))}
        by_step = {s.step_id: s for s in stops}
        points = {p.stop_id: p for p in conn.execute(select(version_points).where(version_points.c.version_id == v.id))}
        cands = {}
        for c in conn.execute(select(point_candidates).where(point_candidates.c.version_id == v.id)):
            cands.setdefault(c.point_id, []).append(c)
        decisions = {d.id: dict(id=d.id, action=d.action, decided_at=d.decided_at,
                                basis=json.loads(d.basis_json).get('text'), revision=d.revision_after)
                     for d in conn.execute(select(point_decisions).where(
                         point_decisions.c.id.in_([p.current_decision_id for p in points.values()
                                                   if p.current_decision_id])))}
        summaries = _stop_summaries(conn, v.id)
        counts = dict(conn.execute(select(version_students.c.stop_id, func.count()).where(
            version_students.c.version_id == v.id).group_by(version_students.c.stop_id)).all())
        from .recheck import plan_candidates, point_hashes  # local: recheck depends on this module
        from .location_library import is_library
        hashes = point_hashes(conn, v) if v.content_state == 'DRAFT' else {}
        out_stops = []
        for s in stops:
            p = points.get(s.id)
            plan = plan_candidates(cands.get(p.id, [])) if p else []
            ref = next((c for c in cands.get(p.id, []) if c.reference_only), None) if p else None
            evidence = json.loads(plan[0].evidence_json) if plan else (json.loads(ref.evidence_json) if ref else {})
            location = dict(evidence)
            if p and p.selected_lon is not None:
                location.update(coordinates=[p.selected_lon, p.selected_lat])
            elif len(plan) == 1:
                location.update(coordinates=[plan[0].lon, plan[0].lat])
            elif len(plan) > 1:
                location.update(status='ambiguous', candidates=[[c.lon, c.lat] for c in plan])
            if ref:
                location['reference_coordinates'] = [ref.lon, ref.lat]
            out_stops.append(dict(seq=s.stop_seq, stop_id=s.id, point_id=p.id if p else None, time=s.planned_time_raw,
                                  raw=s.name_raw, name=s.base_name or s.name_raw, load=s.rider_count,
                                  crossing=s.crossing, page=s.source_page, students=None,
                                  student_count=counts.get(s.id, 0),
                                  student_summary=summaries.get(s.id, student_summary([])),
                                  location_state=p.location_state if p else None,
                                  role=p.point_role if p else None,
                                  selected_candidate_id=p.selected_candidate_id if p else None,
                                  decision=decisions.get(p.current_decision_id) if p else None,
                                  candidates=[dict(id=c.id, label=c.label, coordinates=[c.lon, c.lat],
                                                   source_type=c.source_type, reference_only=c.reference_only,
                                                   input_revision=c.input_revision,
                                                   rederived=bool(json.loads(c.evidence_json or '{}').get('rederived')),
                                                   library=_library_evidence(c))
                                              for c in sorted(cands.get(p.id, []), key=lambda c: not is_library(c))]
                                  if p else [],
                                  review=_point_review(p, v, hashes.get(p.id)) if p else None, map=location))
        # Same place (PRD 7.4.5): a following stop is shown where its leader is, unless a person moved it.
        from .recheck import point_followers  # local: recheck depends on this module
        by_point = {o['point_id']: o for o in out_stops if o['point_id']}
        for follower, leader in point_followers(conn, v).items():
            f, lead = by_point[follower], by_point[leader]
            f['same_place_as'] = lead['seq']
            if points[f['stop_id']].selected_lon is None:
                f['map'] = dict(lead['map'], same_place_as=lead['seq'])
        out_steps = []
        for st in steps:
            if st.kind == 'STOP':
                out_steps.append(dict(kind='stop', seq=by_step[st.id].stop_seq, step_seq=st.step_seq,
                                      time=by_step[st.id].planned_time_raw))
            else:
                m = moves[st.id]
                out_steps.append(dict(kind='move', step_seq=st.step_seq, time=m.time_raw, action=m.action_raw,
                                      road=m.road_raw, dir=m.direction, dist=m.distance_raw, dist_m=m.distance_m,
                                      between_stops=[m.prev_stop_seq, m.next_stop_seq]))
        seq_of_point = {p.id: s.stop_seq for s in stops for p in [points.get(s.id)] if p}
        from .recheck import segment_inputs  # local: recheck depends on this module
        inputs = segment_inputs(conn, v)
        segments = []
        for seg in conn.execute(select(version_segments).where(version_segments.c.version_id == v.id)):
            edges = json.loads(seg.edges_json or '{}')
            item = dict(id=seg.id, from_stop=seq_of_point.get(seg.from_point_id),
                        to_stop=seq_of_point.get(seg.to_point_id),
                        status=edges.get('status') or 'unresolved', check_state=seg.check_state,
                        check_current=seg.input_hash is not None and seg.input_hash == inputs[seg.id]['hash'],
                        route_book_m=edges.get('route_book_m'), per_road=edges.get('per_road'),
                        distance_state=edges.get('distance_state'), dir_notes=edges.get('dir_notes'), bridge=edges.get('bridge'),
                        road_sequence=edges.get('road_sequence'), distance_m=edges.get('distance_m'),
                        turns_verified=False)
            if seg.geometry_json:
                item['coordinates'] = json.loads(seg.geometry_json)
            segments.append(item)
        issues = []
        for c in conn.execute(select(conflicts).where(conflicts.c.version_id == v.id,
                                                      conflicts.c.state != 'SUPERSEDED')):
            detail = json.loads(c.detail_json or '{}')
            if c.kind == 'SOURCE_MISMATCH' and c.object_type == 'VERSION':
                detail['reasons'] = source_reasons(head, out_steps)
            issues.append(dict(id=c.id, kind=c.kind, object_type=c.object_type, object_id=c.object_id,
                               blocking=c.blocking, state=c.state, detail=detail, basis=c.basis,
                               acceptable=c.kind in ACCEPTABLE_KINDS and detail.get('acceptable') is not False))
        located = sum(1 for s in out_stops if s['map'].get('coordinates'))
        return dict(version=dict(_version_summary(conn, v), trip_id=v.trip_id, run=trip.full_run,
                                 main_route=trip.main_route, shift=trip.shift, editable=v.content_state == 'DRAFT' and v.archived_at is None, archived_at=v.archived_at,
                                 replaced_by_version_id=v.replaced_by_version_id),
                    header=dict(route=head.get('route'), operator=head.get('operator_raw'),
                                vehicle=head.get('vehicle_raw'), capacity=head.get('capacity_raw')),
                    run=dict(run=trip.full_run, description=head.get('description'), frequency=head.get('frequency'),
                             h_stops=head.get('h_stops'), h_riders=head.get('h_riders'), h_start=head.get('h_start'),
                             h_end=head.get('h_end'), h_distance=head.get('h_distance'), schools=head.get('schools'),
                             checks=head.get('checks'), stops=out_stops, steps=out_steps, status='needs_review',
                             vehicle=dict(body_group=v.body_group_confirmed, wheelchair_accessible=v.wheelchair_confirmed),
                             map=dict(status='candidate_not_approved', segments=segments, located_stops=located,
                                      total_stops=len(out_stops),
                                      comparison_thresholds=dict(match_m=30, high_m=100))),
                    issues=issues)


def _stop_summaries(conn, version_id):
    rows = conn.execute(select(version_students.c.stop_id, version_students.c.grade, version_students.c.curbside)
                        .where(version_students.c.version_id == version_id)).all()
    by_stop = {}
    for r in rows:
        by_stop.setdefault(r.stop_id, []).append((r.grade, r.curbside))
    return {stop: student_summary(items) for stop, items in by_stop.items()}


def stop_student_summary(engine, actor_login, version_id, stop_id):
    """Counts for one stop: total and met-at-bus by grade. Nothing is decrypted; no name leaves the server."""
    with engine.connect() as conn:
        actor = user_id(conn, actor_login)
        v = _readable(conn, actor, version_id)
        stop = conn.execute(select(version_stops.c.id).where(version_stops.c.id == stop_id,
                                                             version_stops.c.version_id == v.id)).first()
        if not stop:
            raise StoreError('not_found', 404)
        return _stop_summaries(conn, v.id).get(stop_id, student_summary([]))


def stop_students(engine, cipher, actor_login, version_id, stop_id):
    """Not served to the browser until display of student names is authorised (PRD 11)."""
    """Authorise, then decrypt only this stop's students."""
    with engine.connect() as conn:
        actor = user_id(conn, actor_login)
        v = _readable(conn, actor, version_id)
        stop = conn.execute(select(version_stops.c.id).where(version_stops.c.id == stop_id,
                                                             version_stops.c.version_id == v.id)).first()
        if not stop:
            raise StoreError('not_found', 404)
        rows = conn.execute(select(version_students, schools.c.code.label('school_code'))
                            .outerjoin(schools, schools.c.id == version_students.c.school_id)
                            .where(version_students.c.stop_id == stop_id).order_by(version_students.c.seq)).all()
        notes = {n.student_id: n for n in conn.execute(select(version_student_notes).where(
            version_student_notes.c.student_id.in_([r.id for r in rows])))}
        out = []
        for r in rows:
            person = cipher.decrypt_json(r.enc_payload, cipher.context('version_students', 'enc_payload', r.id, v.id))
            flags = (['*'] if r.curbside else []) + (['^'] if r.patrol else [])
            item = dict(name=person.get('name'), grade=r.grade, school=r.school_code, flags=flags, notes=[])
            note = notes.get(r.id)
            if note:
                body = cipher.decrypt_json(note.enc_note, cipher.context('version_student_notes', 'enc_note',
                                                                         note.id, v.id))
                item.update(notes=body.get('notes', []), note_types=body.get('note_types', []),
                            date_mentions=body.get('date_mentions', []), note_category=note.suggested_category,
                            note_category_state=note.category_state)
            out.append(item)
        return out


def update_vehicle(engine, actor_login, version_id, expected_revision, idem_key, body_group, wheelchair, basis):
    if body_group not in BODY_GROUPS or wheelchair not in (True, False, None):
        raise StoreError('invalid_vehicle')
    if not idem_key:
        raise StoreError('idempotency_key_required')
    req = request_hash(dict(rev=expected_revision, body_group=body_group, wheelchair=wheelchair, basis=basis))
    with write_tx(engine) as conn:
        actor = user_id(conn, actor_login)
        v = _readable(conn, actor, version_id)
        done = _idem(conn, actor, 'vehicle', version_id, idem_key, req)  # receipt before revision check
        if done is not None:
            return done
        if v.content_state != 'DRAFT' or v.created_by != actor:
            raise StoreError('version_frozen', 409)
        if v.archived_at is not None:
            raise StoreError('version_archived', 409)
        if v.draft_revision != expected_revision:
            raise StoreError('revision_conflict', 412, draft_revision=v.draft_revision)
        revision = v.draft_revision + 1
        now = utcnow()
        conn.execute(trip_versions.update().where(trip_versions.c.id == v.id).values(
            body_group_confirmed=body_group, wheelchair_confirmed=wheelchair, vehicle_basis=basis or 'user_confirmed',
            draft_revision=revision, saved_at=now, saved_by=actor))
        changed = (body_group, wheelchair) != (v.body_group_confirmed, v.wheelchair_confirmed)
        job = None
        if changed:
            # Vehicle changes invalidate route checks; the recheck worker (PR 3) runs them.
            conn.execute(version_segments.update().where(version_segments.c.version_id == v.id)
                         .values(check_state='STALE'))
            from .review import queue_recheck  # local: review depends on this module
            job = queue_recheck(conn, actor, v.id, revision, 'vehicle_changed')
        _audit(conn, actor, 'VEHICLE_CONFIRMED', 'trip_version', v.id, v.id, idem_key,
               body_group=body_group, wheelchair=wheelchair)
        receipt = dict(version_id=v.id, draft_revision=revision, saved_at=now, body_group=body_group,
                       wheelchair_accessible=wheelchair, recheck_job_id=job)
        _remember(conn, actor, 'vehicle', version_id, idem_key, req, receipt)
        return receipt
