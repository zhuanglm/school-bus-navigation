"""Durable ROUTE_RECHECK worker (persistence PR 3).

Jobs live in processing_jobs and survive restarts. A job is claimed, computed
outside any write transaction, then written back only if the draft revision is
still the one the job was queued for; otherwise its result is discarded and a
job for the current revision is queued. Confirmed positions are never moved.

This is the first-version gate, not a navigation engine: it checks the stop
positions against the route-book road order, directions, turn actions and
distances on the local OSM snapshot. Turn-restriction relations and vehicle
dimensions are not verified and are reported as an explicit open item.
"""
import hashlib
import json
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import select

from .db import new_id, utcnow, write_tx
from .db.schema import (conflicts, point_candidates, processing_jobs, trip_versions, vehicle_routing_profiles,
                        version_moves, version_points, version_segments, version_steps, version_stops)
from .review import queue_recheck
from .store import canonical_hash

ALGORITHM = 'recheck-1'
STALE_RUNNING = timedelta(minutes=10)
ATTACH_M = 50          # a stop further than this from its route-book road is not on that road
DISTANCE_TOLERANCE = (50, .10)  # metres, share of the route-book distance (rounding in the PDF)
log = logging.getLogger(__name__)


def map_fingerprint(folder):
    """Identity of the local road snapshot, part of every check input."""
    if not folder or not Path(folder).is_dir():
        return 'no-map'
    parts = sorted((p.name, p.stat().st_size, int(p.stat().st_mtime)) for p in Path(folder).iterdir()
                   if p.is_file())
    return hashlib.sha256(json.dumps(parts).encode()).hexdigest()[:16]


def segment_inputs(conn, v, network=None):
    """Everything a segment check depends on, with its hash."""
    network = network or map_fingerprint(os.environ.get('MAP_DATA_DIR'))
    points = {p.id: p for p in conn.execute(select(version_points).where(version_points.c.version_id == v.id))}
    moves = conn.execute(select(version_moves, version_steps.c.step_seq)
                         .join(version_steps, version_steps.c.id == version_moves.c.step_id)
                         .where(version_moves.c.version_id == v.id).order_by(version_steps.c.step_seq)).all()
    policy = conn.execute(select(vehicle_routing_profiles.c.u_turn_policy).where(
        vehicle_routing_profiles.c.body_group == v.body_group_confirmed)
        .order_by(vehicle_routing_profiles.c.version.desc())).scalar() or 'FORBID_PUBLIC_ROAD'
    out = {}
    for seg in conn.execute(select(version_segments).where(version_segments.c.version_id == v.id)):
        ends = []
        for pid in (seg.from_point_id, seg.to_point_id):
            p = points[pid]
            ends.append(dict(id=pid, role=p.point_role, state=p.location_state,
                             position=[p.selected_lon, p.selected_lat] if p.selected_lon is not None else None))
        legs = [dict(step_seq=m.step_seq, action=m.action_raw, road=m.road_raw, dir=m.direction,
                     dist=m.distance_raw, dist_m=m.distance_m)
                for m in moves if seg.step_from < m.step_seq < seg.step_to]
        data = dict(start=ends[0], end=ends[1], moves=legs, body_group=v.body_group_confirmed, u_turn=policy,
                    network=network, algorithm=ALGORITHM)
        hashed = dict(data, start={k: ends[0][k] for k in ('role', 'position')},
                      end={k: ends[1][k] for k in ('role', 'position')})
        out[seg.id] = dict(data, hash=canonical_hash(hashed))
    return out


def check_segment(roads, inp):
    """One segment against the route book. Returns state, conflicts and geometry; never invents a road."""
    found = []
    if not inp['start']['position'] or not inp['end']['position']:
        return dict(state='CONFLICT', conflicts=[dict(kind='UNLOCATED', reason='endpoint_without_position')])
    for move in inp['moves']:
        if 'U-TURN' in (move['action'] or '').upper().replace(' ', '-') or 'UTURN' in (move['action'] or '').upper():
            found.append(dict(kind='U_TURN', step_seq=move['step_seq'],
                              acceptable=inp['u_turn'] != 'FORBID_PUBLIC_ROAD',
                              reason='forbidden_for_vehicle' if inp['u_turn'] == 'FORBID_PUBLIC_ROAD'
                              else 'evidence_required'))
    if roads is None:
        return dict(state='FAILED', error='map_unavailable', conflicts=found)
    allowed, path_moves = [], []
    for move in inp['moves']:
        road = roads.road(move['road'] or '')
        if not road:
            return dict(state='CONFLICT', conflicts=found + [dict(kind='MISSING_ROAD', step_seq=move['step_seq'],
                                                                   road_raw=move['road'])])
        if not allowed or allowed[-1] != road:
            allowed.append(road)
        path_moves.append(dict(road=move['road'], dir=move['dir'], action=move['action']))
    if not allowed:
        return dict(state='CONFLICT', conflicts=found + [dict(kind='MISSING_ROAD', reason='no_road_instructions')])
    start = roads.attach(inp['start']['position'], allowed[0], max_offset=ATTACH_M)
    end = roads.attach(inp['end']['position'], allowed[-1], max_offset=ATTACH_M)
    if not start or not end:
        return dict(state='CONFLICT', conflicts=found + [dict(
            kind='MISSING_ROAD', reason='point_not_on_route_book_road',
            endpoint='start' if not start else 'end', road=allowed[0] if not start else allowed[-1])])
    try:
        line, distance = roads.path(start[0], end[0], allowed, moves=path_moves)
        if len(line) < 2:
            raise ValueError('empty_path')
    except ValueError as error:
        return dict(state='CONFLICT', conflicts=found + [dict(kind='DISCONNECTED', reason=str(error) or 'no_path',
                                                               road_sequence=allowed)])
    book = [m['dist_m'] for m in inp['moves']]
    result = dict(geometry=line, road_sequence=allowed, distance_m=round(distance, 1))
    if all(d is not None for d in book):
        expected = sum(book)
        limit = max(DISTANCE_TOLERANCE[0], expected * DISTANCE_TOLERANCE[1])
        result['route_book_m'] = round(expected, 1)
        if abs(distance - expected) > limit:
            found.append(dict(kind='DISTANCE_MISMATCH', route_book_m=round(expected, 1),
                              map_m=round(distance, 1), limit_m=round(limit, 1)))
    return dict(result, state='CONFLICT' if found else 'PASSED', conflicts=found)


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
    return v if v and v.content_state == 'DRAFT' and v.draft_revision == job.input_revision else None


def _supersede(conn, job):
    conn.execute(processing_jobs.update().where(processing_jobs.c.id == job.id).values(
        state='SUPERSEDED', finished_at=utcnow()))
    v = conn.execute(select(trip_versions).where(trip_versions.c.id == job.version_id)).first()
    if v is None or v.content_state != 'DRAFT':
        return
    newer = conn.execute(select(processing_jobs.c.id).where(
        processing_jobs.c.kind == 'ROUTE_RECHECK', processing_jobs.c.version_id == v.id,
        processing_jobs.c.input_revision == v.draft_revision,
        processing_jobs.c.state.in_(('QUEUED', 'RUNNING')))).first()
    if not newer:
        queue_recheck(conn, job.owner_id, v.id, v.draft_revision, 'superseded_job_requeue')


def _derive_dependents(roads, conn, v, inputs, changed):
    """Re-derive route-book distance candidates from moved anchors. Append-only; nothing is moved."""
    out = []
    stops = {s.id: s for s in conn.execute(select(version_stops).where(version_stops.c.version_id == v.id))}
    points = conn.execute(select(version_points).where(version_points.c.version_id == v.id)).all()
    by_seq = {stops[p.stop_id].stop_seq: p for p in points if p.stop_id}
    for p in points:
        if p.id not in changed:
            continue
        refs = [json.loads(c.evidence_json or '{}') for c in conn.execute(select(point_candidates.c.evidence_json)
                .where(point_candidates.c.point_id == p.id, point_candidates.c.source_type == 'ROUTE_BOOK_DISTANCE'))]
        anchors = {r.get('anchor_stop') for r in refs if r.get('anchor_stop') is not None}
        for seq in anchors:
            anchor = by_seq.get(seq)
            if anchor is None or anchor.id not in changed or anchor.selected_lon is None or p.stop_id is None:
                continue
            seg = next((s for s in inputs.values() if {s['start']['id'], s['end']['id']} == {anchor.id, p.id}), None)
            if seg is None or not seg['moves'] or any(m['dist_m'] is None for m in seg['moves']):
                continue
            backwards = seg['start']['id'] == p.id
            moves = [dict(road=m['road'], dir=m['dir'], action=m['action'], dist_m=m['dist_m'], dist=m['dist'],
                          step_seq=m['step_seq']) for m in seg['moves']]
            if backwards:
                moves.reverse()
            road = roads.road(moves[0]['road'] or '')
            attached = roads.attach([anchor.selected_lon, anchor.selected_lat], road, max_offset=ATTACH_M) if road else None
            if not attached:
                continue
            try:
                found = roads.infer_from_anchor(dict(seq=seq, map=dict(node=attached[0], coordinates=attached[1])),
                                                moves, backwards=backwards)
            except ValueError:
                found = []
            out.append((p, seq, found))
    return out


def run_once(engine, roads_factory, network=None):
    """Process one queued job. Returns the job id, or None when the queue is empty."""
    job = _claim(engine)
    if job is None:
        return None
    with engine.connect() as conn:
        v = _current(conn, job)
        inputs = segment_inputs(conn, v, network) if v else None
        existing = {s.id: s for s in conn.execute(select(version_segments).where(
            version_segments.c.version_id == job.version_id))} if v else {}
    if v is None:
        with write_tx(engine) as conn:
            _supersede(conn, job)
        return job.id
    todo = [sid for sid, inp in inputs.items()
            if existing[sid].input_hash != inp['hash'] or existing[sid].check_state not in ('PASSED', 'CONFLICT')]
    reused = [sid for sid in inputs if sid not in todo]
    try:
        roads = roads_factory()
    except Exception:  # noqa: BLE001 - a missing map is reported, not hidden
        log.exception('road map unavailable')
        roads = None
    results = {sid: check_segment(roads, inputs[sid]) for sid in todo}
    derived = []
    if roads is not None:
        try:
            with engine.connect() as conn:
                derived = _derive_dependents(roads, conn, v, inputs,
                                              set(json.loads(job.payload_json or '{}').get('points', [])))
        except Exception:  # noqa: BLE001
            log.exception('dependent derivation failed')
    with write_tx(engine) as conn:
        if _current(conn, job) is None:
            _supersede(conn, job)  # the draft moved on: this result is discarded
            return job.id
        now = utcnow()
        for sid, res in results.items():
            conn.execute(conflicts.update().where(
                conflicts.c.version_id == v.id, conflicts.c.object_type == 'SEGMENT', conflicts.c.object_id == sid,
                conflicts.c.state == 'OPEN').values(state='SUPERSEDED', resolved_at=now))
            for item in res.get('conflicts', []):
                detail = {k: val for k, val in item.items() if k != 'kind'}
                conn.execute(conflicts.insert().values(
                    id=new_id(), version_id=v.id, object_type='SEGMENT', object_id=sid, kind=item['kind'],
                    blocking=True, detail_json=json.dumps(detail), input_revision=job.input_revision,
                    created_at=now))
            edges = dict(status='checked' if res['state'] in ('PASSED', 'CONFLICT') else 'not_checked',
                         road_sequence=res.get('road_sequence'), distance_m=res.get('distance_m'),
                         route_book_m=res.get('route_book_m'), turns_verified=False, error=res.get('error'))
            values = dict(check_state=res['state'], input_revision=job.input_revision,
                          input_hash=inputs[sid]['hash'], network_version=inputs[sid]['network'],
                          profile_version=f"{v.body_group_confirmed}:{inputs[sid]['u_turn']}",
                          algorithm_version=ALGORITHM, checked_at=now, edges_json=json.dumps(edges))
            if res.get('geometry'):
                values['geometry_json'] = json.dumps(res['geometry'])
            conn.execute(version_segments.update().where(version_segments.c.id == sid).values(**values))
        if results and not conn.execute(select(conflicts.c.id).where(
                conflicts.c.version_id == v.id, conflicts.c.kind == 'CHECK_NOT_IMPLEMENTED',
                conflicts.c.state.in_(('OPEN', 'ACCEPTED_WITH_BASIS')))).first():
            conn.execute(conflicts.insert().values(
                id=new_id(), version_id=v.id, object_type='VERSION', object_id=v.id, kind='CHECK_NOT_IMPLEMENTED',
                blocking=True, detail_json=json.dumps(dict(items=['turn_restriction_relations',
                                                                  'vehicle_dimensions'])),
                input_revision=job.input_revision, created_at=now))
        for point, seq, found in derived:
            for item in found:
                conn.execute(point_candidates.insert().values(
                    id=new_id(), version_id=v.id, point_id=point.id, lon=item['coordinates'][0],
                    lat=item['coordinates'][1], source_type='ROUTE_BOOK_DISTANCE', label='re-derived',
                    evidence_json=json.dumps(dict(anchor_stop=seq, backwards=item.get('backwards'),
                                                  evidence=item.get('evidence'), rederived=True)),
                    algorithm_version=ALGORITHM, input_revision=job.input_revision, created_at=now))
            if point.location_state == 'CONFIRMED' and point.selected_lon is not None:
                from prototype.road_geometry import meters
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
        states = [r['state'] for r in results.values()]
        state = 'FAILED' if 'FAILED' in states else 'CONFLICT' if 'CONFLICT' in states else 'SUCCEEDED'
        payload = json.loads(job.payload_json or '{}')
        payload.update(checked=list(results), reused=reused)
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
