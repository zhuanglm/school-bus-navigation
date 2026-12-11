"""Whole-Run approval, freezing, activation and revision drafts (persistence PR 4).

Approval is one transaction over the current draft revision: every point
confirmed, every segment checked for its current input, no open blocking
problem, baseline unchanged, then the navigation-ready rows are compiled and
the version is frozen. A version dated in the future becomes PENDING_EFFECTIVE
and is never active before its date in the authority's time zone; on or after
that date it still needs an explicit activation. Frozen content is never
edited: an edit is a new draft copied from it, with students re-encrypted.
"""
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

from sqlalchemy import func, select

from .db import new_id, utcnow, write_tx
from .db.schema import (audit_log, authority_operators, conflicts, nav_ready_segments, point_candidates,
                        point_decisions, processing_jobs, transport_authorities, trip_grants, trip_versions, trips,
                        vehicle_routing_profiles, version_dates, version_moves, version_points, version_schools,
                        version_run_notes, version_segments, version_steps, version_stops, version_student_notes, version_students)
from .store import StoreError, _audit, _conflict, _idem, _readable, _remember, canonical_hash, request_hash, user_id
from .store import CARRIED
from prototype.road_geometry import meters


def authority_today(conn, trip_id, now=None):
    tz = conn.execute(select(transport_authorities.c.timezone)
                      .join(authority_operators, authority_operators.c.authority_id == transport_authorities.c.id)
                      .join(trips, trips.c.authority_operator_id == authority_operators.c.id)
                      .where(trips.c.id == trip_id)).scalar() or 'America/Toronto'
    return (now or datetime.now(ZoneInfo('UTC'))).astimezone(ZoneInfo(tz)).date(), tz


def _active(conn, trip_id):
    return conn.execute(select(trip_versions.c.id).where(trip_versions.c.trip_id == trip_id,
                                                         trip_versions.c.lifecycle_state == 'ACTIVE')).scalar()


def _granted(conn, actor, trip_id):
    return conn.execute(select(trip_grants.c.id).where(
        trip_grants.c.user_id == actor, trip_grants.c.trip_id == trip_id, trip_grants.c.revoked_at.is_(None),
        (trip_grants.c.valid_until.is_(None)) | (trip_grants.c.valid_until > utcnow()))).first() is not None


def effective_dates(conn, v):
    """Effective-change dates recorded for this version: the confirmed date, and any not yet confirmed."""
    rows = conn.execute(select(version_dates).where(version_dates.c.version_id == v.id,
                                                    version_dates.c.kind == 'EFFECTIVE_CHANGE')).all()
    confirmed = sorted(r.normalized for r in rows if r.state == 'CONFIRMED')
    unclear = [r.id for r in rows if r.state != 'CONFIRMED']
    return (confirmed[-1] if confirmed else None), unclear


def gate(conn, actor, v):
    """The approval checklist for the current revision. Every item is checked; nothing is skipped."""
    from .recheck import point_hashes, segment_inputs
    points = conn.execute(select(version_points).where(version_points.c.version_id == v.id)).all()
    decisions = {d.id: d for d in conn.execute(select(point_decisions).where(point_decisions.c.version_id == v.id))}
    inputs = segment_inputs(conn, v)
    hashes = point_hashes(conn, v)
    # A position is acceptable when a person confirmed it, or the current automatic check found it normal
    # and nobody has started a different choice. Automatic results are never counted as human decisions.
    confirmed = [p.id for p in points if p.location_state == 'CONFIRMED' and p.current_decision_id in decisions
                 and decisions[p.current_decision_id].action == 'CONFIRM']
    automatic = [p.id for p in points if p.id not in confirmed and p.selected_lon is None
                 and p.auto_state == 'NORMAL' and p.auto_input_hash is not None and p.auto_input_hash == hashes.get(p.id)]
    unresolved = [p.id for p in points if p.id not in confirmed and p.id not in automatic]
    segments = conn.execute(select(version_segments).where(version_segments.c.version_id == v.id)).all()
    unchecked = [s.id for s in segments if s.check_state not in ('PASSED', 'CONFLICT')
                 or s.input_hash != inputs[s.id]['hash']]
    failed_inputs = [s.id for s in segments if inputs[s.id]['network'] == 'no-map']
    running = conn.execute(select(func.count()).select_from(processing_jobs).where(
        processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.version_id == v.id,
        processing_jobs.c.state.in_(('QUEUED', 'RUNNING')))).scalar()
    blocking = conn.execute(select(conflicts.c.id, conflicts.c.kind).where(
        conflicts.c.version_id == v.id, conflicts.c.state == 'OPEN', conflicts.c.blocking.is_(True))).all()
    items = [dict(code='points_resolved', ok=not unresolved and bool(points), count=len(unresolved),
                  total=len(points), automatic=len(automatic), confirmed=len(confirmed)),
             dict(code='segments_checked', ok=not unchecked and not failed_inputs and not running,
                  count=len(unchecked), running=running, total=len(segments)),
             dict(code='no_blocking_issues', ok=not blocking, count=len(blocking),
                  kinds=sorted({b.kind for b in blocking})),
             dict(code='access', ok=_granted(conn, actor, v.trip_id), count=0)]
    _, unclear = effective_dates(conn, v)
    # A date whose meaning is not confirmed must not let the version start now (PRD 7.5).
    items.append(dict(code='effective_date_confirmed', ok=not unclear, count=len(unclear)))
    # Listed truthfully; not something a user can settle with text, and not a blocker.
    pending = conn.execute(select(conflicts.c.detail_json).where(
        conflicts.c.version_id == v.id, conflicts.c.kind == 'CHECK_NOT_IMPLEMENTED',
        conflicts.c.state == 'OPEN')).first()
    items.append(dict(code='not_yet_verified', ok=True, info=True, count=0,
                      checks=json.loads(pending.detail_json).get('items', []) if pending else []))
    return items


def approval_status(engine, actor_login, version_id):
    with engine.connect() as conn:
        actor = user_id(conn, actor_login)
        v = _readable(conn, actor, version_id)
        today, tz = authority_today(conn, v.trip_id)
        out = dict(version_id=v.id, draft_revision=v.draft_revision, content_state=v.content_state,
                   lifecycle_state=v.lifecycle_state, effective_from=v.effective_from,
                   active_version_id=_active(conn, v.trip_id), base_version_id=v.base_version_id,
                   today=today.isoformat(), timezone=tz)
        out['archived_at'] = v.archived_at
        if v.content_state == 'DRAFT' and v.created_by == actor and v.archived_at is None:
            out['required_effective_from'] = effective_dates(conn, v)[0]
            out['items'] = gate(conn, actor, v)
            out['ready'] = all(i['ok'] for i in out['items'])
        out['can_activate'] = (v.lifecycle_state == 'PENDING_EFFECTIVE' and v.effective_from is not None
                               and date.fromisoformat(v.effective_from) <= today)
        return out


def _content_hash(conn, v, snapshot, effective_from):
    stops = [list(r) for r in conn.execute(select(version_stops.c.stop_seq, version_stops.c.name_raw,
                                                  version_stops.c.planned_time_raw)
                                           .where(version_stops.c.version_id == v.id)
                                           .order_by(version_stops.c.stop_seq))]
    moves = [list(r) for r in conn.execute(select(version_steps.c.step_seq, version_moves.c.action_raw,
                                                  version_moves.c.road_raw, version_moves.c.direction,
                                                  version_moves.c.distance_raw)
                                           .join(version_steps, version_steps.c.id == version_moves.c.step_id)
                                           .where(version_moves.c.version_id == v.id)
                                           .order_by(version_steps.c.step_seq))]
    points = [list(r) for r in conn.execute(select(version_points.c.step_seq, version_points.c.point_role,
                                                   version_points.c.selected_lon, version_points.c.selected_lat,
                                                   version_points.c.current_decision_id, version_points.c.auto_lon,
                                                   version_points.c.auto_lat, version_points.c.auto_rule)
                                            .where(version_points.c.version_id == v.id)
                                            .order_by(version_points.c.step_seq))]
    segments = [list(r) for r in conn.execute(select(version_segments.c.step_from, version_segments.c.input_hash,
                                                     version_segments.c.geometry_json)
                                              .where(version_segments.c.version_id == v.id)
                                              .order_by(version_segments.c.step_from))]
    return canonical_hash(dict(format=v.format_version, header=json.loads(v.header_json), stops=stops, moves=moves,
                               points=points, segments=segments, vehicle=snapshot, effective_from=effective_from))


def _lon(p):
    """Navigation position: the confirmed choice, else the automatic normal result the gate accepted."""
    return p.selected_lon if p.location_state == 'CONFIRMED' else p.auto_lon


def _lat(p):
    return p.selected_lat if p.location_state == 'CONFIRMED' else p.auto_lat


def _compile(conn, v):
    """Navigation-ready rows: one per checked segment, with the confirmed end positions."""
    points = {p.id: p for p in conn.execute(select(version_points).where(version_points.c.version_id == v.id))}
    moves = conn.execute(select(version_moves.c.id, version_moves.c.action, version_moves.c.direction,
                                version_steps.c.step_seq)
                         .join(version_steps, version_steps.c.id == version_moves.c.step_id)
                         .where(version_moves.c.version_id == v.id)).all()
    segments = conn.execute(select(version_segments).where(version_segments.c.version_id == v.id)
                            .order_by(version_segments.c.step_from)).all()
    for seq, s in enumerate(segments, 1):
        a, b = points[s.from_point_id], points[s.to_point_id]
        first = next((m for m in sorted(moves, key=lambda m: m.step_seq) if s.step_from < m.step_seq < s.step_to),
                     None)
        conn.execute(nav_ready_segments.insert().values(
            id=new_id(), version_id=v.id, seq=seq, from_point_id=a.id, to_point_id=b.id,
            source_move_id=first.id if first else None, maneuver_action=first.action if first else None,
            heading_dir=first.direction if first else None, from_lon=_lon(a), from_lat=_lat(a),
            to_lon=_lon(b), to_lat=_lat(b), geometry_json=s.geometry_json))
    return len(segments)


def _approval_baseline(conn, version_id):
    row = conn.execute(select(audit_log.c.detail_json).where(
        audit_log.c.version_id == version_id, audit_log.c.action == 'VERSION_APPROVED')
        .order_by(audit_log.c.at.desc())).first()
    return json.loads(row.detail_json).get('baseline_active_id') if row else None


def approve(engine, actor_login, version_id, expected_revision, idem_key, body, now=None):
    if not idem_key:
        raise StoreError('idempotency_key_required')
    effective = body.get('effective_from')
    if effective is not None:
        try:
            effective = date.fromisoformat(effective).isoformat()
        except (TypeError, ValueError):
            raise StoreError('invalid_effective_from', 422)
    expected_active = body.get('expected_active_version_id')
    req = request_hash(dict(rev=expected_revision, effective=effective, expected_active=expected_active))
    with write_tx(engine) as conn:
        actor = user_id(conn, actor_login)
        _readable(conn, actor, version_id)
        done = _idem(conn, actor, 'approve', version_id, idem_key, req)  # before any state check
        if done is not None:
            return done
        v = _readable(conn, actor, version_id)
        if v.content_state != 'DRAFT' or v.created_by != actor:
            raise StoreError('version_frozen', 409)
        if v.archived_at is not None:
            raise StoreError('version_archived', 409)
        if v.draft_revision != expected_revision:
            raise StoreError('revision_conflict', 412, draft_revision=v.draft_revision)
        active = _active(conn, v.trip_id)
        # Baseline: the client saw `expected_active`; a revision draft must still be based on the active version.
        if expected_active != active or (v.base_version_id is not None and v.base_version_id != active):
            raise StoreError('baseline_changed', 409, active_version_id=active, base_version_id=v.base_version_id)
        items = gate(conn, actor, v)
        if not all(i['ok'] for i in items):
            raise StoreError('approval_blocked', 409, items=items)  # the draft stays as it is
        recorded, _ = effective_dates(conn, v)
        if recorded is not None:
            # The confirmed date in the version wins; a different date in the request is refused, not merged.
            if effective is not None and effective != recorded:
                raise StoreError('effective_date_mismatch', 409, effective_from=recorded)
            effective = recorded
        today, tz = authority_today(conn, v.trip_id, now)
        future = effective is not None and date.fromisoformat(effective) > today
        profile = conn.execute(select(vehicle_routing_profiles).where(
            vehicle_routing_profiles.c.body_group == v.body_group_confirmed)
            .order_by(vehicle_routing_profiles.c.version.desc())).first()
        snapshot = dict(id=profile.id, code=profile.code, version=profile.version, body_group=profile.body_group,
                        u_turn_policy=profile.u_turn_policy, params=json.loads(profile.params_json),
                        wheelchair=v.wheelchair_confirmed)
        segments = _compile(conn, v)
        effective_from = effective or today.isoformat()
        stamp = utcnow()
        final_hash = _content_hash(conn, v, snapshot, effective_from)
        if not future and active:
            conn.execute(trip_versions.update().where(trip_versions.c.id == active).values(
                lifecycle_state='SUPERSEDED'))
        conn.execute(trip_versions.update().where(trip_versions.c.id == v.id).values(
            content_state='FROZEN', lifecycle_state='PENDING_EFFECTIVE' if future else 'ACTIVE',
            final_content_hash=final_hash, approved_by=actor, approved_at=stamp, vehicle_profile_id=profile.id,
            vehicle_profile_snapshot_json=json.dumps(snapshot), effective_from=effective_from,
            activated_by=None if future else actor, activated_at=None if future else stamp))
        _audit(conn, actor, 'VERSION_APPROVED', 'trip_version', v.id, v.id, idem_key, revision=v.draft_revision,
               baseline_active_id=active, effective_from=effective_from, timezone=tz, future=future,
               final_content_hash=final_hash)
        if not future and active:
            _audit(conn, actor, 'VERSION_SUPERSEDED', 'trip_version', active, active, idem_key, by=v.id)
        receipt = dict(version_id=v.id, lifecycle_state='PENDING_EFFECTIVE' if future else 'ACTIVE',
                       effective_from=effective_from, timezone=tz, final_content_hash=final_hash,
                       nav_ready_segments=segments, superseded_version_id=None if future else active,
                       approved_at=stamp)
        _remember(conn, actor, 'approve', version_id, idem_key, req, receipt)
        return receipt


def activate(engine, actor_login, version_id, idem_key, body, now=None):
    """Explicitly start a pending version on or after its date; never earlier, never on a changed baseline."""
    if not idem_key:
        raise StoreError('idempotency_key_required')
    expected_active = body.get('expected_active_version_id')
    req = request_hash(dict(expected_active=expected_active))
    with write_tx(engine) as conn:
        actor = user_id(conn, actor_login)
        v = _readable(conn, actor, version_id)
        done = _idem(conn, actor, 'activate', version_id, idem_key, req)
        if done is not None:
            return done
        if v.lifecycle_state != 'PENDING_EFFECTIVE':
            raise StoreError('not_pending', 409)
        today, tz = authority_today(conn, v.trip_id, now)
        if date.fromisoformat(v.effective_from) > today:
            raise StoreError('not_yet_effective', 409, effective_from=v.effective_from, today=today.isoformat(),
                             timezone=tz)
        active = _active(conn, v.trip_id)
        if expected_active != active or _approval_baseline(conn, v.id) != active:
            raise StoreError('baseline_changed', 409, active_version_id=active)
        stamp = utcnow()
        if active:
            conn.execute(trip_versions.update().where(trip_versions.c.id == active).values(
                lifecycle_state='SUPERSEDED'))
        conn.execute(trip_versions.update().where(trip_versions.c.id == v.id).values(
            lifecycle_state='ACTIVE', activated_by=actor, activated_at=stamp))
        _audit(conn, actor, 'VERSION_ACTIVATED', 'trip_version', v.id, v.id, idem_key, superseded=active,
               today=today.isoformat(), timezone=tz)
        receipt = dict(version_id=v.id, lifecycle_state='ACTIVE', superseded_version_id=active, activated_at=stamp)
        _remember(conn, actor, 'activate', version_id, idem_key, req, receipt)
        return receipt


def create_revision(engine, cipher, actor_login, version_id, idem_key):
    """Own draft copied from a readable frozen version. An existing own draft on that base is reopened."""
    if not idem_key:
        raise StoreError('idempotency_key_required')
    req = request_hash(dict(source=version_id))
    with write_tx(engine) as conn:
        actor = user_id(conn, actor_login)
        src = _readable(conn, actor, version_id)
        done = _idem(conn, actor, 'revision', version_id, idem_key, req)
        if done is not None:
            return done
        if src.content_state != 'FROZEN':
            raise StoreError('not_frozen', 409)
        existing = conn.execute(select(trip_versions.c.id, trip_versions.c.draft_revision).where(
            trip_versions.c.base_version_id == src.id, trip_versions.c.created_by == actor,
            trip_versions.c.content_state == 'DRAFT', trip_versions.c.archived_at.is_(None))
            .order_by(trip_versions.c.created_at.desc())).first()
        if existing:
            receipt = dict(version_id=existing.id, outcome='RESTORED', draft_revision=existing.draft_revision,
                           base_version_id=src.id)
        else:
            receipt = dict(version_id=_copy(conn, cipher, actor, src), outcome='CREATED', draft_revision=1,
                           base_version_id=src.id)
            from .review import queue_recheck
            queue_recheck(conn, actor, receipt['version_id'], 1, 'revision_created')
            _audit(conn, actor, 'REVISION_DRAFT_CREATED', 'trip_version', receipt['version_id'],
                   receipt['version_id'], idem_key, base=src.id)
        _remember(conn, actor, 'revision', version_id, idem_key, req, receipt)
        return receipt


def _copy(conn, cipher, actor, src):
    vid, now = new_id(), utcnow()
    number = conn.execute(select(func.max(trip_versions.c.version_no)).where(
        trip_versions.c.trip_id == src.trip_id)).scalar() + 1
    conn.execute(trip_versions.insert().values(
        id=vid, trip_id=src.trip_id, version_no=number, upload_run_id=src.upload_run_id,
        parse_result_id=src.parse_result_id, base_version_id=src.id, source_semantic_hash=src.source_semantic_hash,
        format_version=src.format_version, header_json=src.header_json, body_group_pdf_raw=src.body_group_pdf_raw,
        body_group_confirmed=src.body_group_confirmed, wheelchair_confirmed=src.wheelchair_confirmed,
        vehicle_basis=src.vehicle_basis, created_by=actor, created_at=now, saved_by=actor, saved_at=now))
    for row in conn.execute(select(version_schools).where(version_schools.c.version_id == src.id)):
        conn.execute(version_schools.insert().values(version_id=vid, school_id=row.school_id))
    for row in conn.execute(select(version_dates).where(version_dates.c.version_id == src.id)):
        conn.execute(version_dates.insert().values(dict(row._mapping, id=new_id(), version_id=vid)))
    steps, stops, moves = {}, {}, {}
    for row in conn.execute(select(version_steps).where(version_steps.c.version_id == src.id)
                            .order_by(version_steps.c.step_seq)):
        steps[row.id] = new_id()
        conn.execute(version_steps.insert().values(dict(row._mapping, id=steps[row.id], version_id=vid)))
    for row in conn.execute(select(version_stops).where(version_stops.c.version_id == src.id)):
        stops[row.id] = new_id()
        conn.execute(version_stops.insert().values(dict(row._mapping, id=stops[row.id], version_id=vid,
                                                        step_id=steps[row.step_id])))
    for row in conn.execute(select(version_moves).where(version_moves.c.version_id == src.id)):
        moves[row.id] = new_id()
        conn.execute(version_moves.insert().values(dict(row._mapping, id=moves[row.id], version_id=vid,
                                                        step_id=steps[row.step_id])))
    points = {}
    for p in conn.execute(select(version_points).where(version_points.c.version_id == src.id)):
        points[p.id] = new_id()
        conn.execute(version_points.insert().values(
            id=points[p.id], version_id=vid, point_role=p.point_role, stop_id=stops.get(p.stop_id),
            move_id=moves.get(p.move_id), step_seq=p.step_seq, display_label=p.display_label,
            location_state='UNLOCATED', updated_at=now))
        plan, copied = 0, []
        for c in conn.execute(select(point_candidates).where(point_candidates.c.point_id == p.id)):
            conn.execute(point_candidates.insert().values(dict(
                c._mapping, id=new_id(), version_id=vid, point_id=points[p.id], input_revision=1, created_at=now)))
            plan += 0 if c.reference_only else 1
            if not c.reference_only:
                copied.append([c.lon, c.lat])
        if p.location_state == 'CONFIRMED' and p.selected_lon is not None:
            # Confirmed in the approved version: carried as the only plan, so the stop stays normal and
            # settled here. Never written as a new confirmation; the person opens it to change it.
            conn.execute(point_candidates.insert().values(
                id=new_id(), version_id=vid, point_id=points[p.id], lon=p.selected_lon, lat=p.selected_lat,
                source_type='INHERITED', label=f'v{src.version_no}', source_step_seq=p.step_seq,
                evidence_json=json.dumps(dict(origin=CARRIED, base_version_id=src.id, base_point_id=p.id)),
                inherited_decision_id=p.current_decision_id, input_revision=1, created_at=now))
            conn.execute(version_points.update().where(version_points.c.id == points[p.id]).values(
                location_state='HAS_CANDIDATES'))
            continue
        # A chosen position that is one of the copied candidates adds no second choice.
        if p.selected_lon is not None and not any(meters([p.selected_lon, p.selected_lat], c) < 1 for c in copied):
            # The earlier confirmation is a sourced candidate here, never a confirmation.
            conn.execute(point_candidates.insert().values(
                id=new_id(), version_id=vid, point_id=points[p.id], lon=p.selected_lon, lat=p.selected_lat,
                source_type='INHERITED', label=f'v{src.version_no}', source_step_seq=p.step_seq,
                evidence_json=json.dumps(dict(base_version_id=src.id)), inherited_decision_id=p.current_decision_id,
                input_revision=1, created_at=now))
            plan += 1
        conn.execute(version_points.update().where(version_points.c.id == points[p.id]).values(
            location_state='HAS_CANDIDATES' if plan else 'UNLOCATED'))
        if plan > 1:
            _conflict(conn, vid, 'POINT', points[p.id], 'MULTI_CANDIDATE', candidates=plan)
        elif not plan:
            _conflict(conn, vid, 'POINT', points[p.id], 'UNLOCATED', reason='inherited_without_position')
    # Route checks and how their items were settled come along: a segment whose inputs are unchanged keeps
    # its result, so nothing a person already handled is listed again. Changed inputs are checked afresh.
    from .recheck import segment_inputs
    src_hash = {sid: inp['hash'] for sid, inp in segment_inputs(conn, src).items()}
    segments = {}
    for s in conn.execute(select(version_segments).where(version_segments.c.version_id == src.id)):
        segments[s.id] = new_id()
        current = s.check_state in ('PASSED', 'CONFLICT') and s.input_hash == src_hash.get(s.id)
        conn.execute(version_segments.insert().values(
            id=segments[s.id], version_id=vid, from_point_id=points[s.from_point_id],
            to_point_id=points[s.to_point_id], step_from=s.step_from, step_to=s.step_to, edges_json=s.edges_json,
            geometry_json=s.geometry_json, check_state=s.check_state if current else 'NOT_CHECKED',
            input_revision=1, network_version=s.network_version, profile_version=s.profile_version,
            algorithm_version=s.algorithm_version, checked_at=s.checked_at if current else None))
    new_hash = segment_inputs(conn, conn.execute(select(trip_versions).where(trip_versions.c.id == vid)).first())
    for old, new in segments.items():
        conn.execute(version_segments.update().where(version_segments.c.id == new,
                                                     version_segments.c.check_state != 'NOT_CHECKED')
                     .values(input_hash=new_hash[new]['hash']))
    ids = {'POINT': points, 'SEGMENT': segments, 'VERSION': {src.id: vid}}
    for c in conn.execute(select(conflicts).where(conflicts.c.version_id == src.id,
                                                  conflicts.c.state.in_(('OPEN', 'ACCEPTED_WITH_BASIS')))):
        target = ids.get(c.object_type, {}).get(c.object_id)
        if target is None:
            continue
        if c.object_type == 'POINT' and c.kind in ('MULTI_CANDIDATE', 'UNLOCATED'):
            continue  # restated from the copied candidates
        conn.execute(conflicts.insert().values(dict(c._mapping, id=new_id(), version_id=vid, object_id=target,
                                                    input_revision=1, created_at=now)))
    students = {}
    for s in conn.execute(select(version_students).where(version_students.c.version_id == src.id)):
        students[s.id] = new_id()
        blob, kv = cipher.reencrypt(s.enc_payload, cipher.context('version_students', 'enc_payload', s.id, src.id),
                                    cipher.context('version_students', 'enc_payload', students[s.id], vid))
        conn.execute(version_students.insert().values(dict(s._mapping, id=students[s.id], version_id=vid,
                                                           stop_id=stops[s.stop_id], enc_payload=blob,
                                                           key_version=kv)))
    for n in conn.execute(select(version_student_notes).where(version_student_notes.c.version_id == src.id)):
        nid = new_id()
        blob, kv = cipher.reencrypt(n.enc_note, cipher.context('version_student_notes', 'enc_note', n.id, src.id),
                                    cipher.context('version_student_notes', 'enc_note', nid, vid))
        conn.execute(version_student_notes.insert().values(dict(n._mapping, id=nid, version_id=vid,
                                                                student_id=students[n.student_id], enc_note=blob,
                                                                key_version=kv)))
    for n in conn.execute(select(version_run_notes).where(version_run_notes.c.version_id == src.id)):
        nid = new_id()
        blob, kv = cipher.reencrypt(n.enc_note, cipher.context('version_run_notes', 'enc_note', n.id, src.id),
                                    cipher.context('version_run_notes', 'enc_note', nid, vid))
        conn.execute(version_run_notes.insert().values(id=nid, version_id=vid, enc_note=blob, key_version=kv))
    return vid
