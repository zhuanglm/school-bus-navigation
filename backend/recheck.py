"""Durable ROUTE_RECHECK worker (persistence PR 3).

Jobs live in processing_jobs and survive restarts. A job is claimed, computed
outside any write transaction, then written back only if the draft revision is
still the one the job was queued for; otherwise its result is discarded and a
job for the current revision is queued. Confirmed positions are never moved.

Checks run the saved Run through route_pipeline.build_route, the same
locate-and-route pipeline as the upload preview: the same road resolution,
school-access aliases and bindings, arrival-heading and turn constraints,
anchor inference and position order (chosen, carried, library, own
candidate). A fixed position is attached to the same roads and never moved. Distance and U-turn policy are compared on top of that result.
Turn-restriction relations and vehicle dimensions are not verified and are
reported as an explicit open item.
"""
import copy
import hashlib
import json
import logging
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from .db import new_id, utcnow, write_tx
from .db.schema import (conflicts, trips, point_candidates, processing_jobs, trip_versions, vehicle_routing_profiles,
                        version_moves, version_points, version_segments, version_steps, version_stops)
from .review import queue_recheck
from .location_library import is_library
from .map_builder import distance_rounding_m
from .route_pipeline import build_route, choose, same_place
from .store import canonical_hash
from prototype.road_geometry import meters

ALGORITHM = 'recheck-11'  # 6: exception-only, 30 m; 7: confirmed ends record length differences only;
#                          8: only without route issues; 9: per-point and per-segment input hashes;
#                          10: same-place stops follow the stop before them (PRD 7.4.5);
#                          11: a same-place group shares the position any member was located at
# Bump ALGORITHM whenever matching or check logic changes (backend/README.md): saved routes keep showing old
# results as current until it changes.
STALE_RUNNING = timedelta(minutes=10)
# docs/REVIEW-UX-CORRECTIONS.md section 2: one business tolerance for map comparison.
# |difference| <= 30 m (unrounded) is normal: no confirmation, no written basis.
# Beyond it, or when no difference can be computed, a person handles it. Route
# errors (missing road, order, DIR, turns, U-turn without basis, entrance
# semantics) are separate checks and are never passed by this tolerance.
# Printed precision of route-book distances is kept as source information only.
TOLERANCE_M = 30.0
SAME_POINT_M = 1.0    # a library position this close to the Run's own one is the same point (owner, 2026-12-10)
POINT_RULE = 'point-30m-3'  # 2: library positions agreeing with this Run are normal; 3: the same point in any direction
TOLERANCE_RULE = dict(rule='business_tolerance', tolerance_m=TOLERANCE_M)
log = logging.getLogger(__name__)


def map_fingerprint(folder):
    """Identity of the local road snapshot, part of every check input."""
    if not folder or not Path(folder).is_dir():
        return 'no-map'
    parts = sorted((p.name, p.stat().st_size, int(p.stat().st_mtime)) for p in Path(folder).iterdir()
                   if p.is_file())
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def run_input(conn, v):
    """The Run in the parser's own shape, rebuilt from the saved version, and the user-chosen positions."""
    stops = {s.step_id: s for s in conn.execute(select(version_stops).where(version_stops.c.version_id == v.id))}
    moves = {m.step_id: m for m in conn.execute(select(version_moves).where(version_moves.c.version_id == v.id))}
    points = conn.execute(select(version_points).where(version_points.c.version_id == v.id)).all()
    steps, run_stops = [], []
    for st in conn.execute(select(version_steps).where(version_steps.c.version_id == v.id)
                           .order_by(version_steps.c.step_seq)):
        if st.kind == 'STOP':
            s = stops[st.id]
            steps.append(dict(kind='stop', seq=s.stop_seq, step_seq=st.step_seq, time=s.planned_time_raw,
                              page=s.source_page))
            run_stops.append(dict(seq=s.stop_seq, name=s.base_name or s.name_raw, raw=s.name_raw,
                                  intersection_qualifier=s.corner, crossing=s.crossing, load=s.rider_count,
                                  time=s.planned_time_raw, page=s.source_page))
        else:
            m = moves[st.id]
            steps.append(dict(kind='move', step_seq=st.step_seq, time=m.time_raw, action=m.action_raw,
                              road=m.road_raw, dir=m.direction, dist=m.distance_raw, dist_m=m.distance_m,
                              page=m.source_page, between_stops=[m.prev_stop_seq, m.next_stop_seq]))
    seq_of = {s.id: s.stop_seq for s in stops.values()}
    by_seq = {seq_of[p.stop_id]: p for p in points if p.stop_id}
    pinned = {seq: [p.selected_lon, p.selected_lat] for seq, p in by_seq.items() if p.selected_lon is not None}
    cands = {}
    for c in conn.execute(select(point_candidates).where(point_candidates.c.version_id == v.id)
                          .order_by(point_candidates.c.created_at, point_candidates.c.id)):
        cands.setdefault(c.point_id, []).append(c)
    # Without a human choice, a point with one current plan candidate is checked at that candidate.
    sources = {}
    planned = {}
    for seq, p in by_seq.items():
        plan = plan_candidates(cands.get(p.id, []))
        if seq not in pinned and len(plan) == 1:
            planned[seq] = [plan[0].lon, plan[0].lat]
            sources[seq] = 'carried' if is_carried(plan[0]) else 'library' if is_library(plan[0]) else 'candidate'
    # Same place (PRD 7.4.5): a following stop is checked where its leader is, whatever its own candidates.
    followers = same_place(steps)
    for seq, leader in followers.items():
        pinned.pop(seq, None)
        planned.pop(seq, None)
        sources.pop(seq, None)
        position = pinned.get(leader) or planned.get(leader)
        if position:
            planned[seq] = position
            sources[seq] = sources.get(leader, 'carried' if leader in pinned else 'candidate')
    trip_run = conn.execute(select(trips.c.full_run).where(trips.c.id == v.trip_id)).scalar()
    # Settled by a person: confirmed here, or carried unchanged from a version where a person confirmed it.
    confirmed = sorted(seq for seq, p in by_seq.items() if p.location_state == 'CONFIRMED' or (
        seq not in pinned and any(is_carried(c) for c in plan_candidates(cands.get(p.id, [])))))
    confirmed = sorted(set(confirmed) | {seq for seq, leader in followers.items() if leader in confirmed})
    return dict(run=dict(run=trip_run, stops=run_stops, steps=steps), pinned=pinned, planned=planned, sources=sources,
                points=by_seq, candidates=cands, confirmed=confirmed, followers=followers)


def plan_candidates(cands):
    """Current plan candidates of a point.

    Positions from the library of confirmed positions come first and stand alone
    when present (PRD 8.1: library, then map, then route-book inference). Otherwise
    route-book candidates, where re-derived ones replace those derived again from.
    """
    carried = [c for c in cands if is_carried(c)]
    if carried:  # unchanged from the version in use: the position a person confirmed there
        return carried
    library = [c for c in cands if is_library(c)]
    if library:
        return library
    return own_candidates(cands)


def is_carried(candidate):
    return candidate.source_type == 'INHERITED' and \
        json.loads(candidate.evidence_json or '{}').get('origin') == 'unchanged_from_active'


def own_candidates(cands):
    """This Run's own route-book / map candidates, ignoring library positions."""
    plan = [c for c in cands if not c.reference_only and not is_library(c) and not is_carried(c)]
    newer = [c for c in plan if json.loads(c.evidence_json or '{}').get('rederived')]
    if newer:
        latest = max(c.input_revision or 0 for c in newer)
        plan = [c for c in newer if (c.input_revision or 0) == latest]
    return plan


def point_auto(point, cands, open_kinds=()):
    """Automatic location result of one point. Never a user decision.

    NORMAL: one current candidate and either an independent map reference within
    30 m (distance unrounded) or a candidate located by name rather than inferred.
    REVIEW: several candidates, offset > 30 m, an inferred candidate without any
    reference, or an open point problem. UNAVAILABLE: nothing to compare.
    """
    plan = plan_candidates(cands)
    reference = next((c for c in cands if c.reference_only), None)
    if open_kinds:
        return dict(state='REVIEW', reason='open_point_problem', kinds=sorted(open_kinds))
    if not plan:
        return dict(state='UNAVAILABLE', reason='no_candidate')
    if len(plan) > 1:
        return dict(state='REVIEW', reason='multiple_candidates',
                    candidates=[dict(id=c.id, label=c.label, position=[c.lon, c.lat]) for c in plan])
    c = plan[0]
    detail = dict(candidate_id=c.id, source=c.source_type, position=[c.lon, c.lat], tolerance_m=TOLERANCE_M)
    if is_carried(c):
        # Stop unchanged since the version in use, where a person confirmed this position.
        return dict(detail, state='NORMAL', reason='unchanged_from_active',
                    base_version_id=json.loads(c.evidence_json or '{}').get('base_version_id'))
    if is_library(c):
        # A position a person confirmed on another Run: offered first, and a person confirms it here too.
        evidence = json.loads(c.evidence_json or '{}')
        detail.update(confirmed_at=evidence.get('confirmed_at'), same_direction=evidence.get('same_direction'),
                      approach_dir=evidence.get('approach_dir'))
        if reference is not None:
            detail.update(reference_distance_m=meters([c.lon, c.lat], [reference.lon, reference.lat]))
        # Normal without a click when this Run's own route-book / map position agrees: within 30 m
        # (unrounded) and the bus arrives the same way as on the Run where a person confirmed it.
        own = own_candidates(cands)
        gaps = [meters([c.lon, c.lat], [o.lon, o.lat]) for o in own]
        if gaps:
            detail.update(own_position=[own[gaps.index(min(gaps))].lon, own[gaps.index(min(gaps))].lat],
                          distance_m=min(gaps))
        if gaps and min(gaps) <= TOLERANCE_M and evidence.get('same_direction'):
            return dict(detail, state='NORMAL', reason='library_agrees')
        if gaps and min(gaps) <= SAME_POINT_M:
            # This Run's own position is the very same point (e.g. both the intersection node): neither says
            # which side the bus stops on, so a different travel direction changes nothing. Noted, not asked.
            return dict(detail, state='NORMAL', reason='library_same_point')
        why = 'library_without_own_position' if not gaps else \
            'library_direction_differs' if not evidence.get('same_direction') else 'library_offset'
        return dict(detail, state='REVIEW', reason=why)
    if reference is not None:
        d = meters([c.lon, c.lat], [reference.lon, reference.lat])
        detail.update(reference=[reference.lon, reference.lat], distance_m=d)
        return dict(detail, state='NORMAL' if d <= TOLERANCE_M else 'REVIEW',
                    reason='within_tolerance' if d <= TOLERANCE_M else 'position_offset')
    if c.source_type == 'ROUTE_BOOK_DISTANCE':
        return dict(detail, state='REVIEW', reason='inferred_without_reference')  # no comparison is claimed
    return dict(detail, state='NORMAL', reason='located_without_reference')


def point_hash(cands):
    """Input of one point's automatic location result: its own candidates and the rule. Nothing else."""
    return canonical_hash(dict(rule=POINT_RULE, algorithm=ALGORITHM, candidates=sorted(
        (c.id, c.lon, c.lat, bool(c.reference_only), c.source_type, c.input_revision or 0,
         bool(json.loads(c.evidence_json or '{}').get('rederived'))) for c in cands)))


def point_followers(conn, v):
    """{follower point id: leader point id} for stops at the same place as the stop before them (PRD 7.4.5)."""
    stops = {s.step_id: s.stop_seq for s in conn.execute(
        select(version_stops.c.step_id, version_stops.c.stop_seq).where(version_stops.c.version_id == v.id))}
    steps = [dict(kind='stop', seq=stops[st.id]) if st.kind == 'STOP' else dict(kind='move')
             for st in conn.execute(select(version_steps.c.id, version_steps.c.kind).where(
                 version_steps.c.version_id == v.id).order_by(version_steps.c.step_seq))]
    seq_of = {s.id: s.stop_seq for s in conn.execute(select(version_stops.c.id, version_stops.c.stop_seq).where(
        version_stops.c.version_id == v.id))}
    point_of = {seq_of[p.stop_id]: p.id for p in conn.execute(select(
        version_points.c.id, version_points.c.stop_id).where(version_points.c.version_id == v.id)) if p.stop_id}
    return {point_of[f]: point_of[lead] for f, lead in same_place(steps).items() if f in point_of and lead in point_of}


def leader_state(leader):
    """What a same-place follower's automatic result depends on: its leader's settled or automatic position."""
    return dict(state=leader.location_state, decision=leader.current_decision_id,
                selected=[leader.selected_lon, leader.selected_lat], auto=leader.auto_state,
                auto_hash=leader.auto_input_hash, auto_position=[leader.auto_lon, leader.auto_lat])


def follower_hash(own_hash, leader):
    return canonical_hash(dict(own=own_hash, same_place_as=leader.id, leader=leader_state(leader)))


def point_hashes(conn, v):
    """Current input hash of every point of the version, for telling current automatic results from old ones."""
    cands = {}
    for c in conn.execute(select(point_candidates).where(point_candidates.c.version_id == v.id)):
        cands.setdefault(c.point_id, []).append(c)
    rows = {r.id: r for r in conn.execute(select(version_points).where(version_points.c.version_id == v.id))}
    hashes = {pid: point_hash(cands.get(pid, [])) for pid in rows}
    for follower, leader in point_followers(conn, v).items():
        hashes[follower] = follower_hash(hashes[follower], rows[leader])
    return hashes


def segment_inputs(conn, v, network=None):
    """Everything a segment's check depends on, hashed per segment.

    The validated builder runs on the whole Run, but a segment's result only
    depends on the route-book steps, the positions and roles of its two stops
    and of the stop before it (arrival heading), the vehicle and the map.
    Positions are the effective ones: the person's choice, else the single
    current candidate. Whether a stop is confirmed is not an input: it only
    decides whether a length difference is recorded or listed, which is
    updated in place without rerunning the route (reclassify_lengths).
    """
    network = network or map_fingerprint(os.environ.get('MAP_DATA_DIR'))
    data = run_input(conn, v)
    policy = conn.execute(select(vehicle_routing_profiles.c.u_turn_policy).where(
        vehicle_routing_profiles.c.body_group == v.body_group_confirmed)
        .order_by(vehicle_routing_profiles.c.version.desc())).scalar() or 'FORBID_PUBLIC_ROAD'
    effective = {**data['planned'], **data['pinned']}
    roles = {seq: p.point_role for seq, p in data['points'].items()}
    common = canonical_hash(dict(run=data['run'], body_group=v.body_group_confirmed, u_turn=policy,
                                 network=network, algorithm=ALGORITHM))
    order = [s['seq'] for s in data['run']['stops']]
    seq_of_point = {p.id: seq for seq, p in data['points'].items()}
    out = {}
    for seg in conn.execute(select(version_segments).where(version_segments.c.version_id == v.id)):
        legs = [m for m in data['run']['steps'] if m['kind'] == 'move' and seg.step_from < m['step_seq'] < seg.step_to]
        a, b = seq_of_point.get(seg.from_point_id), seq_of_point.get(seg.to_point_id)
        before = order[order.index(a) - 1] if a in order and order.index(a) > 0 else None
        local = [(seq, effective.get(seq), roles.get(seq)) for seq in (before, a, b)]
        out[seg.id] = dict(from_stop=a, to_stop=b, moves=legs, u_turn=policy, network=network,
                           hash=canonical_hash(dict(common=common, segment=[seg.from_point_id, seg.to_point_id],
                                                    local=local)))
    return out


def _length_conflict(pending, route_book_m, map_m):
    return dict(kind='DISTANCE_MISMATCH', roads=pending, route_book_m=route_book_m, map_m=map_m,
                tolerance=TOLERANCE_RULE)


def reclassify_lengths(conn, v, point_id, now):
    """After a confirmation or reopening that did not move anything: update only the length classification
    of the point's own segments. Nothing is rerouted, and no other item is touched.

    Both stops confirmed by a person and no other issue on the segment: differences over 30 m are recorded.
    Otherwise they are listed again (unless already settled by a person).
    """
    inputs = segment_inputs(conn, v)
    data = run_input(conn, v)
    confirmed = {data['points'][seq].id for seq in data['confirmed']}
    changed = []
    for seg in conn.execute(select(version_segments).where(
            version_segments.c.version_id == v.id,
            (version_segments.c.from_point_id == point_id) | (version_segments.c.to_point_id == point_id))):
        edges = json.loads(seg.edges_json or '{}')
        if seg.check_state not in ('PASSED', 'CONFLICT') or seg.input_hash != inputs[seg.id]['hash'] \
                or not edges.get('per_road'):
            continue  # not checked for the current positions: the worker will classify it
        rows = edges['per_road']
        pending = [r for r in rows if r.get('deviation_m') is not None and abs(r['deviation_m']) > TOLERANCE_M]
        items = conn.execute(select(conflicts).where(
            conflicts.c.version_id == v.id, conflicts.c.object_type == 'SEGMENT', conflicts.c.object_id == seg.id,
            conflicts.c.state.in_(('OPEN', 'ACCEPTED_WITH_BASIS')))).all()
        length = [c for c in items if c.kind == 'DISTANCE_MISMATCH' and not json.loads(c.detail_json or '{}')
                  .get('incomplete')]
        other_open = [c for c in items if c.state == 'OPEN' and c not in length]
        # A navigation bridge that differs from the route book is always confirmed by a person.
        record = bool(pending) and not other_open and {seg.from_point_id, seg.to_point_id} <= confirmed \
            and not any(r.get('bridged') for r in pending)
        for r in pending:
            r['status'] = 'RECORDED' if record else 'REVIEW'
        if pending:
            edges['distance_state'] = 'RECORDED' if record else 'REVIEW'
        if record:
            conn.execute(conflicts.update().where(conflicts.c.id.in_([c.id for c in length if c.state == 'OPEN']))
                         .values(state='SUPERSEDED', resolution='length_recorded_ends_confirmed', resolved_at=now))
        elif pending and not length:
            item = _length_conflict(pending, edges.get('route_book_m'), edges.get('distance_m'))
            conn.execute(conflicts.insert().values(
                id=new_id(), version_id=v.id, object_type='SEGMENT', object_id=seg.id, kind=item.pop('kind'),
                blocking=True, detail_json=json.dumps(item), input_revision=v.draft_revision, created_at=now))
        still_open = conn.execute(select(conflicts.c.id).where(
            conflicts.c.version_id == v.id, conflicts.c.object_type == 'SEGMENT', conflicts.c.object_id == seg.id,
            conflicts.c.state == 'OPEN')).first()
        conn.execute(version_segments.update().where(version_segments.c.id == seg.id).values(
            check_state='CONFLICT' if still_open else 'PASSED', edges_json=json.dumps(edges)))
        changed.append(seg.id)
    return changed


def source_precision_m(raw):
    """Half of the last printed digit of a route-book distance. Source information only, never a tolerance."""
    if not re.match(r'[\d.]+\s*(km|m)$', (raw or '').strip()):
        return None
    return distance_rounding_m(raw)


def distance_rows(moves, per_road):
    """Every road occurrence in route order with route-book length, map length and signed difference.

    NORMAL when |map - route book| <= 30 m on unrounded values, REVIEW beyond it.
    A total never offsets one road against another.
    """
    by_step = {m['step_seq']: m for m in moves}
    rows = []
    for road in per_road:
        group = [by_step[s] for s in road['step_seqs'] if s in by_step]
        expected = sum(m['dist_m'] for m in group)
        matched = road.get('matched_exact_m', road['matched_m'])
        delta = matched - expected
        rows.append(dict(road=road['road'], distance_raw=[m['dist'] for m in group], expected_m=expected,
                         matched_m=matched, deviation_m=delta, step_seqs=road['step_seqs'],
                         tolerance_m=TOLERANCE_M, source_precision_m=[source_precision_m(m['dist']) for m in group],
                         status='NORMAL' if abs(delta) <= TOLERANCE_M else 'REVIEW',
                         **({'bridged': True} if road.get('bridged') else {})))
    return rows


def check_run(roads, data, inputs):
    """Run the validated builder on the saved Run with the chosen positions, then read off each segment."""
    run = copy.deepcopy(data['run'])
    pinned = {**data['planned'], **data['pinned']}  # human choice first, else the single current candidate
    positions = choose(selected={seq: dict(coordinates=p) for seq, p in data['pinned'].items()},
                       **{source: {seq: dict(coordinates=p) for seq, p in data['planned'].items()
                                   if data.get('sources', {}).get(seq, 'candidate') == source}
                          for source in ('carried', 'library', 'candidate')})
    build_route(roads, run, positions)   # the same pipeline as the upload preview
    by_pair = {(s['from_stop'], s['to_stop']): s for s in run['map']['segments']}
    stops = {s['seq']: s for s in run['stops']}
    results = {}
    for sid, inp in inputs.items():
        found = [dict(kind='U_TURN', step_seq=m['step_seq'], acceptable=inp['u_turn'] != 'FORBID_PUBLIC_ROAD',
                      reason='forbidden_for_vehicle' if inp['u_turn'] == 'FORBID_PUBLIC_ROAD' else 'evidence_required')
                 for m in inp['moves'] if re.search(r'U[- ]?TURN', (m['action'] or '').upper())]
        ends = [stops.get(inp['from_stop']), stops.get(inp['to_stop'])]
        if any(e is None or e['seq'] not in pinned for e in ends):
            results[sid] = dict(state='CONFLICT', conflicts=found + [dict(kind='UNLOCATED',
                                                                          reason='endpoint_without_position')])
            continue
        loose = [e['seq'] for e in ends if 'node' not in e['map']]
        if loose:
            results[sid] = dict(state='CONFLICT', conflicts=found + [dict(kind='MISSING_ROAD',
                                                                          reason='point_not_on_route_book_road',
                                                                          stops=loose)])
            continue
        seg = by_pair.get((inp['from_stop'], inp['to_stop']), {})
        if not seg.get('coordinates'):
            reason = seg.get('reason') or 'no_path'
            kind = 'MISSING_ROAD' if reason == 'missing_road_instructions' else 'DISCONNECTED'
            item = dict(kind=kind, reason=reason)
            if seg.get('missing_road'):
                item['road'] = seg['missing_road']  # route-book name of the road the map does not have
            if seg.get('diagnosis'):
                item['diagnosis'] = seg['diagnosis']  # what the map has instead, for a person to check
            results[sid] = dict(state='CONFLICT', conflicts=found + [item])
            continue
        if not inp['moves'] and seg.get('status') == 'same_place':
            # Same place (PRD 7.4.5): the bus does not move; nothing to route or measure.
            results[sid] = dict(geometry=seg['coordinates'], road_sequence=[], distance_m=0, route_book_m=0,
                                per_road=[], distance_state='NORMAL', same_place=True, state='CONFLICT' if found else 'PASSED',
                                conflicts=found)
            continue
        res = dict(geometry=seg['coordinates'], road_sequence=seg.get('road_sequence'),
                   distance_m=seg.get('distance_m'), dir_notes=seg.get('dir_notes'), bridge=seg.get('bridge'))
        book = [m['dist_m'] for m in inp['moves']]
        complete = bool(book) and all(d is not None for d in book)
        res['route_book_m'] = round(sum(book), 1) if complete else None
        # Every road occurrence of every segment is recorded; nothing is passed by default.
        if not complete or seg.get('per_road') is None:
            res['distance_state'] = 'REVIEW'
            found.append(dict(kind='DISTANCE_MISMATCH', incomplete=True,
                              reason='route_book_distance_missing' if not complete else 'per_road_not_split',
                              route_book_m=res['route_book_m'], map_m=seg['distance_m'], tolerance=TOLERANCE_RULE))
        else:
            res['per_road'] = distance_rows(inp['moves'], seg['per_road'])
            pending = [r for r in res['per_road'] if r['status'] != 'NORMAL']
            res['distance_state'] = 'REVIEW' if pending else 'NORMAL'
            if pending and not found and not any(r.get('bridged') for r in pending) \
                    and {inp['from_stop'], inp['to_stop']} <= set(data['confirmed']):
                # Both stops were confirmed by a person and the roads, order, directions and turns matched:
                # the length difference is recorded with both values, not a second confirmation.
                # With an end only automatically normal it stays listed: a length difference helps find
                # a misplaced position, though it is not a full position check.
                for r in pending:
                    r['status'] = 'RECORDED'
                res['distance_state'], pending = 'RECORDED', []
            if pending:  # one item per segment, settled once
                found.append(_length_conflict(pending, res['route_book_m'], seg['distance_m']))
        results[sid] = dict(res, state='CONFLICT' if found else 'PASSED', conflicts=found)
    return results, run


def _claim(engine, now=None):
    now = now or datetime.now(timezone.utc)
    with write_tx(engine) as conn:
        # A job left RUNNING by a crashed worker is safe to run again.
        conn.execute(processing_jobs.update().where(
            processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.state == 'RUNNING',
            processing_jobs.c.started_at < (now - STALE_RUNNING).isoformat()).values(state='QUEUED'))
        job = conn.execute(select(processing_jobs).where(
            processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.state == 'QUEUED')
            .order_by(processing_jobs.c.created_at).limit(1)).first()
        if job is None:
            return None
        conn.execute(processing_jobs.update().where(processing_jobs.c.id == job.id).values(
            state='RUNNING', attempts=job.attempts + 1, started_at=utcnow()))
        return job


def _current(conn, job):
    v = conn.execute(select(trip_versions).where(trip_versions.c.id == job.version_id)).first()
    return v if v and v.content_state == 'DRAFT' and v.archived_at is None \
        and v.draft_revision == job.input_revision else None


def _points_of(job):
    return json.loads(job.payload_json or '{}').get('points', [])


def _supersede(conn, job):
    """Discard a job's result. Its pending dependants move to the job for the current revision."""
    conn.execute(processing_jobs.update().where(processing_jobs.c.id == job.id).values(
        state='SUPERSEDED', finished_at=utcnow()))
    v = conn.execute(select(trip_versions).where(trip_versions.c.id == job.version_id)).first()
    if v is None or v.content_state != 'DRAFT' or v.archived_at is not None:
        return
    newer = conn.execute(select(processing_jobs).where(
        processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.version_id == v.id,
        processing_jobs.c.input_revision == v.draft_revision, processing_jobs.c.state == 'QUEUED')).first()
    if newer:
        payload = json.loads(newer.payload_json or '{}')
        payload['points'] = sorted(set(payload.get('points', [])) | set(_points_of(job)))
        conn.execute(processing_jobs.update().where(processing_jobs.c.id == newer.id).values(
            payload_json=json.dumps(payload)))
    else:
        queue_recheck(conn, job.owner_id, v.id, v.draft_revision, 'superseded_job_requeue', _points_of(job))


def _derive_dependents(roads, built, data, changed, candidates):
    """Candidates for points inferred from a changed anchor, from the validated builder. Nothing is moved.

    Unchosen points take the builder's own new location. Chosen points keep
    their position; the builder's inference from the anchor is compared with it.
    """
    out = []
    stops = {s['seq']: s for s in built['stops']}
    steps = built['steps']
    index = {s['seq']: i for i, s in enumerate(steps) if s['kind'] == 'stop'}
    for seq, point in data['points'].items():
        if point.id not in changed:
            continue
        anchors = {json.loads(c.evidence_json or '{}').get('anchor_stop') for c in candidates.get(point.id, [])
                   if c.source_type == 'ROUTE_BOOK_DISTANCE'} - {None}
        for anchor_seq in anchors:
            anchor = stops.get(anchor_seq)
            if anchor is None or data['points'].get(anchor_seq) is None or \
                    data['points'][anchor_seq].id not in changed or 'node' not in anchor['map']:
                continue
            if seq in data['pinned'] or seq in data['planned']:
                lo, hi = sorted((index[anchor_seq], index[seq]))
                moves = [m for m in steps[lo + 1:hi] if m['kind'] == 'move']
                backwards = index[seq] < index[anchor_seq]
                try:
                    found = roads.infer_from_anchor(anchor, list(reversed(moves)) if backwards else moves,
                                                    backwards=backwards)
                except ValueError:
                    found = []
            else:
                own = stops[seq]['map']
                found = [dict(coordinates=own['coordinates'], evidence=own.get('inference', {}).get('evidence'),
                              backwards=own.get('inference', {}).get('backwards'))] \
                    if own.get('status') == 'distance_inferred_candidate' else []
            out.append((point, anchor_seq, found))
    return out


def _found_for_unlocated(built, data):
    """Points still without a plan candidate that the current builder can now place or explain.

    A draft saved before a locating rule improved (e.g. route-book inference for intersection stops) keeps
    its unlocated points; a recheck offers what the builder finds now, as an unconfirmed candidate, and
    otherwise records the current reason. Nothing chosen by a person is touched.
    """
    from .store import CANDIDATE_SOURCE
    stops = {s['seq']: s for s in built['stops']}
    out = []
    for seq, point in data['points'].items():
        stop = stops.get(seq)
        if stop is None or point.selected_lon is not None or plan_candidates(data['candidates'].get(point.id, [])):
            continue
        location = stop.get('map') or {}
        if location.get('status') == 'fixed_position':
            location = location.get('original_location') or {}
        found = []
        if location.get('coordinates') and location.get('status') in CANDIDATE_SOURCE:
            found.append((location['coordinates'], CANDIDATE_SOURCE[location['status']]))
        for coords in location.get('candidates') or []:
            coords = coords.get('coordinates') if isinstance(coords, dict) else coords
            if coords:
                found.append((coords, 'INTERSECTION' if location.get('reason') == 'multiple_intersections'
                              else 'ROUTE_BOOK_DISTANCE'))
        evidence = {k: location.get(k) for k in ('status', 'reason', 'basis', 'algorithm_version',
                                                 'location_comparison', 'review_required',
                                                 'not_independent_validation', 'same_place_as') if k in location}
        inference = location.get('inference') or {}
        if inference.get('anchor_stop') is not None:
            evidence.update(anchor_stop=inference['anchor_stop'], backwards=inference.get('backwards'))
        evidence['found_on_recheck'] = True
        reason = {k: location[k] for k in ('roads', 'inference_error') if location.get(k)}
        reason['reason'] = location.get('reason') or location.get('status')
        out.append((point, found, evidence, location.get('algorithm_version'), reason))
    return out


def _write_point_auto(conn, v, data, now):
    """Record the automatic location result of every point, separately from any human decision."""
    # UNLOCATED / MULTI_CANDIDATE only restate the candidate count, which is judged here from the current
    # candidates; other point problems (e.g. a changed anchor) keep the point with a person.
    counted = {'UNLOCATED': lambda n: n == 0, 'MULTI_CANDIDATE': lambda n: n > 1}
    open_kinds = {}
    follower_ids = {data['points'][seq].id for seq in data.get('followers', {}) if seq in data['points']}
    for c in conn.execute(select(conflicts.c.id, conflicts.c.object_id, conflicts.c.kind).where(
            conflicts.c.version_id == v.id, conflicts.c.object_type == 'POINT', conflicts.c.state == 'OPEN')):
        point = next((p for p in data['points'].values() if p.id == c.object_id), None)
        if c.kind in counted and point is not None:
            if point.id in follower_ids:
                # A same-place stop takes its leader's position; its own candidate count says nothing.
                conn.execute(conflicts.update().where(conflicts.c.id == c.id).values(
                    state='SUPERSEDED', resolution='same_place', resolved_at=now))
            elif not counted[c.kind](len(plan_candidates(data['candidates'].get(point.id, [])))):
                conn.execute(conflicts.update().where(conflicts.c.id == c.id).values(
                    state='SUPERSEDED', resolution='candidate_count_changed', resolved_at=now))
            continue
        open_kinds.setdefault(c.object_id, set()).add(c.kind)
    current = {p.id: p for p in conn.execute(select(version_points).where(version_points.c.version_id == v.id))}
    followers = data.get('followers', {})
    # Leaders first (lower stop numbers), so a follower is judged from its leader's fresh result.
    for seq in sorted(data['points']):
        point = data['points'][seq]
        own = point_hash(data['candidates'].get(point.id, []))
        if seq in followers and followers[seq] in data['points']:
            leader = conn.execute(select(version_points).where(
                version_points.c.id == data['points'][followers[seq]].id)).one()
            auto = follower_auto(followers[seq], leader)
            input_hash = follower_hash(own, leader)
        else:
            auto = point_auto(current[point.id], data['candidates'].get(point.id, []), open_kinds.get(point.id, ()))
            input_hash = own
        position = auto.get('position') if auto['state'] == 'NORMAL' else None
        conn.execute(version_points.update().where(version_points.c.id == point.id).values(
            auto_state=auto['state'], auto_lon=position[0] if position else None,
            auto_lat=position[1] if position else None, auto_detail_json=json.dumps(auto),
            auto_rule=f'{POINT_RULE}/{ALGORITHM}', auto_input_hash=input_hash, auto_checked_at=now))


def follower_auto(leader_seq, leader):
    """A stop at the same place as the stop before it follows that stop: normal once the leader is settled."""
    detail = dict(reason='same_place', same_place_as=leader_seq)
    if leader.location_state == 'CONFIRMED' and leader.selected_lon is not None:
        return dict(detail, state='NORMAL', position=[leader.selected_lon, leader.selected_lat], leader='confirmed')
    if leader.selected_lon is None and leader.auto_state == 'NORMAL' and leader.auto_lon is not None:
        return dict(detail, state='NORMAL', position=[leader.auto_lon, leader.auto_lat], leader='automatic')
    return dict(detail, state='REVIEW', reason='same_place_leader_open')


def run_once(engine, roads_factory, network=None):
    """Process one queued job. Returns the job id, or None when the queue is empty."""
    job = _claim(engine)
    if job is None:
        return None
    with engine.connect() as conn:
        v = _current(conn, job)
        if v is not None:
            inputs = segment_inputs(conn, v, network)
            data = run_input(conn, v)
            candidates = data['candidates']
    if v is None:
        with write_tx(engine) as conn:
            _supersede(conn, job)
        return job.id
    try:
        roads = roads_factory()
    except Exception:  # noqa: BLE001 - a missing map is reported, not hidden
        log.exception('road map unavailable')
        roads = None
    derived = []
    unlocated = []
    if roads is None:
        results = {sid: dict(state='FAILED', error='map_unavailable', conflicts=[]) for sid in inputs}
    else:
        try:
            results, built = check_run(roads, data, inputs)
            derived = _derive_dependents(roads, built, data, set(_points_of(job)), candidates)
            unlocated = _found_for_unlocated(built, data)
        except Exception:  # noqa: BLE001 - a failed check is visible and retryable, never a pass
            log.exception('route check failed')
            results = {sid: dict(state='FAILED', error='check_failed', conflicts=[]) for sid in inputs}
    with write_tx(engine) as conn:
        if _current(conn, job) is None:
            _supersede(conn, job)  # the draft moved on: this result is discarded
            return job.id
        now = utcnow()
        current = {r.id: r for r in conn.execute(select(
            version_segments.c.id, version_segments.c.check_state, version_segments.c.input_hash).where(
            version_segments.c.version_id == v.id))}
        for sid, res in results.items():
            seg = current.get(sid)
            unchanged = seg is not None and seg.check_state in ('PASSED', 'CONFLICT') \
                and seg.input_hash == inputs[sid]['hash'] and res['state'] in ('PASSED', 'CONFLICT')
            settled = {c.kind for c in conn.execute(select(conflicts.c.kind).where(
                conflicts.c.version_id == v.id, conflicts.c.object_type == 'SEGMENT', conflicts.c.object_id == sid,
                conflicts.c.state == 'ACCEPTED_WITH_BASIS'))} if unchanged else set()
            if unchanged and not conn.execute(select(conflicts.c.id).where(
                    conflicts.c.version_id == v.id, conflicts.c.object_type == 'SEGMENT',
                    conflicts.c.object_id == sid, conflicts.c.state == 'OPEN')).first():
                # Nothing this segment depends on changed and nothing is open: keep its result and how its
                # items were settled, so an item a person already handled is not listed again.
                continue
            conn.execute(conflicts.update().where(
                conflicts.c.version_id == v.id, conflicts.c.object_type == 'SEGMENT', conflicts.c.object_id == sid,
                conflicts.c.state == 'OPEN').values(state='SUPERSEDED', resolved_at=now))
            for item in res.get('conflicts', []):
                if item['kind'] in settled:
                    continue  # same inputs as when a person settled it
                detail = {k: val for k, val in item.items() if k != 'kind'}
                conn.execute(conflicts.insert().values(
                    id=new_id(), version_id=v.id, object_type='SEGMENT', object_id=sid, kind=item['kind'],
                    blocking=True, detail_json=json.dumps(detail), input_revision=job.input_revision,
                    created_at=now))
            edges = dict(status='checked' if res['state'] in ('PASSED', 'CONFLICT') else 'not_checked',
                         road_sequence=res.get('road_sequence'), distance_m=res.get('distance_m'),
                         route_book_m=res.get('route_book_m'), per_road=res.get('per_road'), distance_state=res.get('distance_state'), turns_verified=False, error=res.get('error'),
                         dir_notes=res.get('dir_notes'), bridge=res.get('bridge'))
            values = dict(check_state=res['state'], input_revision=job.input_revision,
                          input_hash=inputs[sid]['hash'], network_version=inputs[sid]['network'],
                          profile_version=f"{v.body_group_confirmed}:{inputs[sid]['u_turn']}",
                          algorithm_version=ALGORITHM, checked_at=now, edges_json=json.dumps(edges))
            if res.get('geometry'):
                values['geometry_json'] = json.dumps(res['geometry'])
            conn.execute(version_segments.update().where(version_segments.c.id == sid).values(**values))
        # Checks the system does not do yet are listed truthfully, not settled by a written basis.
        conn.execute(conflicts.update().where(
            conflicts.c.version_id == v.id, conflicts.c.kind == 'CHECK_NOT_IMPLEMENTED',
            conflicts.c.state == 'OPEN', conflicts.c.blocking.is_(True)).values(blocking=False))
        if any(r['state'] in ('PASSED', 'CONFLICT') for r in results.values()) and not conn.execute(
                select(conflicts.c.id).where(
                    conflicts.c.version_id == v.id, conflicts.c.kind == 'CHECK_NOT_IMPLEMENTED',
                    conflicts.c.state.in_(('OPEN', 'ACCEPTED_WITH_BASIS')))).first():
            conn.execute(conflicts.insert().values(
                id=new_id(), version_id=v.id, object_type='VERSION', object_id=v.id, kind='CHECK_NOT_IMPLEMENTED',
                blocking=False, detail_json=json.dumps(dict(items=['turn_restriction_relations',
                                                                   'vehicle_dimensions'])),
                input_revision=job.input_revision, created_at=now))
        rederived_auto = False
        for point, seq, found in derived:
            known = [[c.lon, c.lat] for c in candidates.get(point.id, [])]
            for item in found:
                if any(meters(item['coordinates'], k) < 1 for k in known):
                    continue
                known.append(item['coordinates'])
                conn.execute(point_candidates.insert().values(
                    id=new_id(), version_id=v.id, point_id=point.id, lon=item['coordinates'][0],
                    lat=item['coordinates'][1], source_type='ROUTE_BOOK_DISTANCE', label='re-derived',
                    evidence_json=json.dumps(dict(anchor_stop=seq, backwards=item.get('backwards'),
                                                  evidence=item.get('evidence'), rederived=True)),
                    algorithm_version=ALGORITHM, input_revision=job.input_revision, created_at=now))
                rederived_auto = rederived_auto or point.selected_lon is None
            if point.location_state == 'CONFIRMED' and point.selected_lon is not None:
                near = [meters([point.selected_lon, point.selected_lat], c['coordinates']) for c in found]
                conn.execute(conflicts.update().where(
                    conflicts.c.version_id == v.id, conflicts.c.object_type == 'POINT',
                    conflicts.c.object_id == point.id, conflicts.c.kind == 'BASELINE_CHANGED',
                    conflicts.c.state == 'OPEN').values(state='SUPERSEDED', resolved_at=now))
                if not near or min(near) > 20:
                    conn.execute(conflicts.insert().values(
                        id=new_id(), version_id=v.id, object_type='POINT', object_id=point.id,
                        kind='BASELINE_CHANGED', blocking=True,
                        detail_json=json.dumps(dict(anchor_stop=seq, nearest_m=round(min(near), 1) if near else None,
                                                    acceptable=False)),
                        input_revision=job.input_revision, created_at=now))
        for point, found, evidence, algorithm, reason in unlocated:
            labels = 'abcdefghijklmnopqrstuvwxyz'
            seq = next(k for k, p in data['points'].items() if p.id == point.id)
            for i, (coords, source) in enumerate(found):
                conn.execute(point_candidates.insert().values(
                    id=new_id(), version_id=v.id, point_id=point.id, lon=coords[0], lat=coords[1],
                    source_type=source, label=f'{seq}{labels[i]}' if len(found) > 1 else str(seq),
                    source_step_seq=point.step_seq, evidence_json=json.dumps(evidence),
                    algorithm_version=algorithm, input_revision=job.input_revision, created_at=now))
            if found:
                rederived_auto = True
            else:   # still unlocated: show the current reason, not the one from when the draft was saved
                for c in conn.execute(select(conflicts.c.id).where(
                        conflicts.c.version_id == v.id, conflicts.c.object_type == 'POINT',
                        conflicts.c.object_id == point.id, conflicts.c.kind == 'UNLOCATED',
                        conflicts.c.state == 'OPEN')):
                    conn.execute(conflicts.update().where(conflicts.c.id == c.id).values(
                        detail_json=json.dumps(reason)))
        data['candidates'] = {}  # re-read: candidates may have been added above
        for c in conn.execute(select(point_candidates).where(point_candidates.c.version_id == v.id)
                              .order_by(point_candidates.c.created_at, point_candidates.c.id)):
            data['candidates'].setdefault(c.point_id, []).append(c)
        _write_point_auto(conn, v, data, now)
        if rederived_auto:  # an unchosen point now sits at its re-derived candidate: check again at it
            queue_recheck(conn, job.owner_id, v.id, v.draft_revision, 'rederived_candidates')
        states = [r['state'] for r in results.values()]
        state = 'FAILED' if 'FAILED' in states else 'CONFLICT' if 'CONFLICT' in states else 'SUCCEEDED'
        payload = json.loads(job.payload_json or '{}')
        payload.update(checked=list(results))
        conn.execute(processing_jobs.update().where(processing_jobs.c.id == job.id).values(
            state=state, finished_at=now, payload_json=json.dumps(payload),
            error_code=next((r.get('error') for r in results.values() if r.get('error')), None)))
    return job.id


def run_forever(engine, roads_factory, poll_seconds=5, stop=None):
    import time
    while stop is None or not stop.is_set():
        try:
            if run_once(engine, roads_factory) is None:
                time.sleep(poll_seconds)
        except Exception:  # noqa: BLE001 - keep the worker alive; the job stays visible as RUNNING/FAILED
            log.exception('recheck worker error')
            time.sleep(poll_seconds)
