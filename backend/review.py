"""Point review, conflict handling and recheck requests (persistence PR 3).

A point decision is one server transaction: idempotency record first, then the
draft revision check, then the append-only decision, the point projection,
stale segment checks and a durable ROUTE_RECHECK job. The response is sent only
after that commit; it never means the route was checked or approved.
"""
import json
import math

from sqlalchemy import func, or_, select

from .db import new_id, utcnow, write_tx
from .db.schema import (POINT_ROLES, conflicts, manual_edits, point_candidates, point_decisions, processing_jobs,
                        trip_versions, version_points, version_segments, version_stops)
from .store import ACCEPTABLE_KINDS, StoreError, _audit, _idem, _readable, _remember, request_hash, user_id

ACTIONS = ('SAVE_SELECTION', 'CONFIRM', 'REOPEN')
# Conflicts about where a point is. A CONFIRM decision answers them; it never
# closes segment conflicts such as a distance difference (ARCHITECTURE 5.6).
POINT_LOCATION_KINDS = ('UNLOCATED', 'MULTI_CANDIDATE', 'BASELINE_CHANGED')


def _text(basis):
    return ' '.join(str((basis or {}).get('text') or '').split())


def _position(body):
    manual = body.get('manual_position')
    if manual is None:
        return None
    try:
        lon, lat = float(manual['longitude']), float(manual['latitude'])
    except (KeyError, TypeError, ValueError):
        raise StoreError('invalid_position', 422)
    if not (math.isfinite(lon) and math.isfinite(lat) and -180 <= lon <= 180 and -90 <= lat <= 90):
        raise StoreError('invalid_position', 422)
    return lon, lat


def _validate(body):
    action = body.get('action')
    if action not in ACTIONS:
        raise StoreError('invalid_action', 422)
    candidate, manual = body.get('candidate_id'), _position(body)
    role = body.get('role')
    if role is not None and role not in POINT_ROLES:
        raise StoreError('invalid_role', 422)
    if action == 'REOPEN':
        if candidate or manual:
            raise StoreError('reopen_takes_no_position', 422)
    elif bool(candidate) == bool(manual):
        # Exactly one source of position: a candidate or a manual position, never both.
        raise StoreError('position_source_required', 422)
    basis = body.get('basis') or {}
    if not isinstance(basis, dict):
        raise StoreError('invalid_basis', 422)
    return action, candidate, manual, role, basis


def _stale_segments(conn, version_id, point_ids):
    rows = conn.execute(select(version_segments.c.id).where(
        version_segments.c.version_id == version_id,
        or_(version_segments.c.from_point_id.in_(point_ids), version_segments.c.to_point_id.in_(point_ids)))).all()
    ids = [r.id for r in rows]
    if ids:
        conn.execute(version_segments.update().where(version_segments.c.id.in_(ids)).values(check_state='STALE'))
    return ids


def dependents(conn, version_id, point_id):
    """Points whose route-book distance candidates were inferred from this point."""
    seq = conn.execute(select(version_stops.c.stop_seq).join(version_points, version_points.c.stop_id ==
                                                             version_stops.c.id)
                       .where(version_points.c.id == point_id)).scalar()
    if seq is None:
        return []
    out = set()
    for c in conn.execute(select(point_candidates.c.point_id, point_candidates.c.evidence_json).where(
            point_candidates.c.version_id == version_id, point_candidates.c.source_type == 'ROUTE_BOOK_DISTANCE')):
        if json.loads(c.evidence_json or '{}').get('anchor_stop') == seq and c.point_id != point_id:
            out.add(c.point_id)
    return sorted(out)


def queue_recheck(conn, actor, version_id, revision, reason, points=(), segments=()):
    """Durable job in the caller's transaction. Older queued jobs of this draft are superseded."""
    # Points still waiting for dependency work in replaced jobs are carried over, never dropped.
    pending = set(points)
    for old in conn.execute(select(processing_jobs.c.payload_json).where(
            processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.version_id == version_id,
            processing_jobs.c.state == 'QUEUED')):
        pending |= set(json.loads(old.payload_json or '{}').get('points', []))
    points = sorted(pending)
    conn.execute(processing_jobs.update().where(
        processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.version_id == version_id,
        processing_jobs.c.state == 'QUEUED').values(state='SUPERSEDED', finished_at=utcnow()))
    job = new_id()
    conn.execute(processing_jobs.insert().values(
        id=job, kind='ROUTE_RECHECK', state='QUEUED', owner_id=actor, version_id=version_id,
        input_revision=revision,
        payload_json=json.dumps(dict(reason=reason, points=list(points), segments=list(segments))),
        created_at=utcnow()))
    return job


def _own_draft(conn, actor, version_id):
    v = _readable(conn, actor, version_id)
    if v.content_state != 'DRAFT' or v.created_by != actor:
        raise StoreError('version_frozen', 409)
    if v.archived_at is not None:
        raise StoreError('version_archived', 409)   # replaced by a newer upload: history only
    return v


def decide_point(engine, actor_login, version_id, point_id, expected_revision, idem_key, body):
    if not idem_key:
        raise StoreError('idempotency_key_required')
    action, candidate_id, manual, role, basis = _validate(body)
    req = request_hash(dict(rev=expected_revision, point=point_id, body=body))
    with write_tx(engine) as conn:
        actor = user_id(conn, actor_login)
        _readable(conn, actor, version_id)
        done = _idem(conn, actor, 'point', f'{version_id}:{point_id}', idem_key, req)  # before revision check
        if done is not None:
            return done
        v = _own_draft(conn, actor, version_id)
        point = conn.execute(select(version_points).where(version_points.c.id == point_id,
                                                          version_points.c.version_id == v.id)).first()
        if point is None:
            raise StoreError('not_found', 404)
        if v.draft_revision != expected_revision:
            raise StoreError('revision_conflict', 412, draft_revision=v.draft_revision)
        candidate = None
        if candidate_id:
            candidate = conn.execute(select(point_candidates).where(
                point_candidates.c.id == candidate_id, point_candidates.c.point_id == point.id,
                point_candidates.c.version_id == v.id)).first()
            if candidate is None:
                raise StoreError('candidate_mismatch', 422)
        new_role = role or point.point_role
        lon, lat = (candidate.lon, candidate.lat) if candidate else manual if manual else (None, None)
        # A written note is always optional (REVIEW-UX-CORRECTIONS section 4 and the owner's decision of
        # 2026-12-08): choosing one of the listed positions, placing one by hand, changing a role or reopening
        # is recorded with who, when, and the before and after values; text is added only if the person wants.
        from .recheck import plan_candidates  # local: recheck imports this module
        everything = conn.execute(select(point_candidates).where(point_candidates.c.point_id == point.id)).all()
        plan = plan_candidates(everything)
        # Where the route was checked through this stop before the decision: the person's choice, else the
        # single current candidate. Confirming that same position changes nothing on the route.
        was_at = [point.selected_lon, point.selected_lat] if point.selected_lon is not None else \
            ([plan[0].lon, plan[0].lat] if len(plan) == 1 else None)
        previous = dict(role=point.point_role, state=point.location_state, candidate_id=point.selected_candidate_id,
                        position=[point.selected_lon, point.selected_lat] if point.selected_lon is not None else None,
                        decision_id=point.current_decision_id)
        if action == 'REOPEN':
            lon, lat = point.selected_lon, point.selected_lat
            state = 'PENDING_REVIEW' if lon is not None else ('HAS_CANDIDATES' if plan else 'UNLOCATED')
            candidate_ref = point.selected_candidate_id
        else:
            state = 'CONFIRMED' if action == 'CONFIRM' else 'PENDING_REVIEW'
            candidate_ref = candidate.id if candidate else None
        revision, now, decision = v.draft_revision + 1, utcnow(), new_id()
        stored_basis = dict(text=_text(basis) or None, source_step_ids=basis.get('source_step_ids') or [],
                            kind='written' if _text(basis) else 'structured_choice')
        conn.execute(point_decisions.insert().values(
            id=decision, version_id=v.id, point_id=point.id, action=action, candidate_id=candidate_ref,
            lon=lon if action != 'REOPEN' else None, lat=lat if action != 'REOPEN' else None,
            role_snapshot=new_role, entry_exit_json=json.dumps(body.get('entry_exit')) if body.get('entry_exit')
            else None, previous_json=json.dumps(previous), basis_json=json.dumps(stored_basis), actor_id=actor,
            decided_at=now, revision_before=v.draft_revision, revision_after=revision, operation_id=idem_key))
        conn.execute(version_points.update().where(version_points.c.id == point.id).values(
            point_role=new_role, selected_candidate_id=candidate_ref, selected_lon=lon, selected_lat=lat,
            location_state=state, current_decision_id=decision, updated_at=now))
        conn.execute(trip_versions.update().where(trip_versions.c.id == v.id).values(
            draft_revision=revision, calibration_revision=v.calibration_revision + 1, saved_at=now, saved_by=actor))
        now_at = [lon, lat] if lon is not None else ([plan[0].lon, plan[0].lat] if len(plan) == 1 else None)
        moved = now_at != was_at or new_role != point.point_role
        conn.execute(manual_edits.insert().values(
            id=new_id(), version_id=v.id, object_type='POINT', object_id=point.id, field='location',
            before_json=json.dumps(previous), after_json=json.dumps(dict(role=new_role, state=state,
                                                                         candidate_id=candidate_ref,
                                                                         position=[lon, lat])),
            basis=stored_basis['text'], actor_id=actor, operation_id=idem_key, decision_id=decision, created_at=now))
        if action == 'CONFIRM':
            conn.execute(conflicts.update().where(
                conflicts.c.version_id == v.id, conflicts.c.object_type == 'POINT',
                conflicts.c.object_id == point.id, conflicts.c.state == 'OPEN',
                conflicts.c.kind.in_(POINT_LOCATION_KINDS)).values(
                state='RESOLVED', resolution='point_confirmed', basis=f'decision:{decision}', resolved_by=actor,
                resolved_at=now))
        affected_points, segments, job = [point.id], [], None
        if moved:
            # The route through this stop changed: its segments and the points inferred from it are checked
            # again. Their current items stay listed, marked as updating, until the check replaces them.
            affected_points += dependents(conn, v.id, point.id)
            segments = _stale_segments(conn, v.id, affected_points)
            job = queue_recheck(conn, actor, v.id, revision, 'point_decision', affected_points, segments)
        else:
            # Same position, same role: nothing is rerouted. Only the length classification of this stop's own
            # segments can change (both ends confirmed -> recorded; reopened -> listed again).
            from .recheck import reclassify_lengths  # local: recheck imports this module
            segments = reclassify_lengths(conn, v, point.id, now)
        from .location_library import record_point  # a confirmed position joins the library; reopening retires it
        record_point(conn, v.id, point.id, now)
        _audit(conn, actor, f'POINT_{action}', 'version_point', point.id, v.id, idem_key, decision_id=decision)
        receipt = dict(saved_at=now, draft_revision=revision, version_id=v.id, point_id=point.id,
                       location_state=state, role=new_role, decision_id=decision,
                       affected_points=affected_points, affected_segments=segments, recheck_job_id=job)
        _remember(conn, actor, 'point', f'{version_id}:{point_id}', idem_key, req, receipt)
        return receipt


def accept_conflict(engine, actor_login, version_id, conflict_id, expected_revision, idem_key, basis):
    """Record that the user accepts a known, explained difference. Never closes location or road gaps."""
    if not idem_key:
        raise StoreError('idempotency_key_required')
    text = _text(basis)
    req = request_hash(dict(rev=expected_revision, conflict=conflict_id, basis=text))
    with write_tx(engine) as conn:
        actor = user_id(conn, actor_login)
        _readable(conn, actor, version_id)
        done = _idem(conn, actor, 'conflict', f'{version_id}:{conflict_id}', idem_key, req)
        if done is not None:
            return done
        v = _own_draft(conn, actor, version_id)
        row = conn.execute(select(conflicts).where(conflicts.c.id == conflict_id,
                                                   conflicts.c.version_id == v.id)).first()
        if row is None:
            raise StoreError('not_found', 404)
        if v.draft_revision != expected_revision:
            raise StoreError('revision_conflict', 412, draft_revision=v.draft_revision)
        if row.state != 'OPEN':
            raise StoreError('conflict_not_open', 409)
        if row.kind not in ACCEPTABLE_KINDS or json.loads(row.detail_json or '{}').get('acceptable') is False:
            raise StoreError('conflict_needs_fix', 422)
        # One click for every acceptable item; a note is optional. Route errors are never acceptable (above).
        text = text or ('route_book_length_confirmed' if row.kind == 'DISTANCE_MISMATCH' else 'confirmed_without_note')
        revision, now = v.draft_revision + 1, utcnow()
        conn.execute(conflicts.update().where(conflicts.c.id == row.id).values(
            state='ACCEPTED_WITH_BASIS', resolution='accepted_with_basis', basis=text, resolved_by=actor,
            resolved_at=now))
        conn.execute(trip_versions.update().where(trip_versions.c.id == v.id).values(
            draft_revision=revision, saved_at=now, saved_by=actor))
        _audit(conn, actor, 'CONFLICT_ACCEPTED', 'conflict', row.id, v.id, idem_key, kind=row.kind)
        receipt = dict(saved_at=now, draft_revision=revision, conflict_id=row.id, state='ACCEPTED_WITH_BASIS')
        _remember(conn, actor, 'conflict', f'{version_id}:{conflict_id}', idem_key, req, receipt)
        return receipt


def request_recheck(engine, actor_login, version_id, expected_revision, idem_key):
    """Retry checks for the current revision. The same input is not queued twice."""
    if not idem_key:
        raise StoreError('idempotency_key_required')
    req = request_hash(dict(rev=expected_revision))
    with write_tx(engine) as conn:
        actor = user_id(conn, actor_login)
        _readable(conn, actor, version_id)
        done = _idem(conn, actor, 'recheck', version_id, idem_key, req)
        if done is not None:
            return done
        v = _own_draft(conn, actor, version_id)
        if v.draft_revision != expected_revision:
            raise StoreError('revision_conflict', 412, draft_revision=v.draft_revision)
        pending = conn.execute(select(processing_jobs.c.id).where(
            processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.version_id == v.id,
            processing_jobs.c.input_revision == v.draft_revision,
            processing_jobs.c.state.in_(('QUEUED', 'RUNNING')))).first()
        if pending:
            receipt = dict(recheck_job_id=pending.id, draft_revision=v.draft_revision, queued=False)
        else:
            receipt = dict(recheck_job_id=queue_recheck(conn, actor, v.id, v.draft_revision, 'user_request'),
                           draft_revision=v.draft_revision, queued=True)
        _remember(conn, actor, 'recheck', version_id, idem_key, req, receipt)
        return receipt


def checks(engine, actor_login, version_id):
    """Check state for the current revision; results computed for other inputs are marked not current."""
    from .recheck import segment_inputs  # local import: recheck imports this module
    with engine.connect() as conn:
        actor = user_id(conn, actor_login)
        v = _readable(conn, actor, version_id)
        inputs = segment_inputs(conn, v)
        segments = []
        for seg in conn.execute(select(version_segments).where(version_segments.c.version_id == v.id)):
            current = seg.input_hash is not None and seg.input_hash == inputs[seg.id]['hash']
            segments.append(dict(id=seg.id, from_point_id=seg.from_point_id, to_point_id=seg.to_point_id,
                                 check_state=seg.check_state if current or seg.check_state in
                                 ('NOT_CHECKED', 'STALE', 'FAILED') else 'STALE',
                                 current=current, checked_at=seg.checked_at, input_revision=seg.input_revision))
        jobs = [dict(id=j.id, state=j.state, input_revision=j.input_revision, error_code=j.error_code,
                     created_at=j.created_at, started_at=j.started_at, finished_at=j.finished_at)
                for j in conn.execute(select(processing_jobs).where(
                    processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.version_id == v.id)
                    .order_by(processing_jobs.c.created_at.desc()).limit(5))]
        for job in jobs:
            if job['state'] == 'QUEUED':   # checks of any Run the worker takes first (counts only, nothing else)
                job['queue_ahead'] = conn.execute(select(func.count()).select_from(processing_jobs).where(
                    processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.id != job['id'],
                    (processing_jobs.c.state == 'RUNNING') | ((processing_jobs.c.state == 'QUEUED') &
                                                             (processing_jobs.c.created_at < job['created_at']))
                )).scalar()
        return dict(draft_revision=v.draft_revision, segments=segments, jobs=jobs)
