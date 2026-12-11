"""Library of positions confirmed by a person, shared across Runs of one transport authority (PRD 8.1).

Lookup order for every stop: the library first; then the map (address,
intersection, school access); then route-book inference. A library hit is a
candidate only: it is shown first and preselected, and a person still confirms
it. Nothing here writes a CONFIRM or moves a confirmed position.

Stored: the route-book stop name, a normalised match key, the stopping
position, the direction the bus arrives from, and who confirmed it when.
No student data. Addresses are kept in plain text (owner's decision,
2026-12-08): they are public map information kept only to correct where the
bus actually stops.
"""
import json
import re

from sqlalchemy import select

from .db import new_id, utcnow
from .db.schema import (authority_operators, location_library, point_candidates, point_decisions, transport_authorities,
                        trip_versions, trips, version_moves, version_points, version_steps, version_stops)

RULE = 'library-key-2'  # 2: apostrophes join the word
ORIGIN = 'location_library'
WORDS = {'STREET': 'ST', 'ROAD': 'RD', 'DRIVE': 'DR', 'AVENUE': 'AVE', 'AV': 'AVE', 'CRESCENT': 'CRES',
         'BOULEVARD': 'BLVD', 'COURT': 'CRT', 'CT': 'CRT', 'PLACE': 'PL', 'LANE': 'LN', 'TERRACE': 'TERR',
         'CIRCLE': 'CIR', 'PARKWAY': 'PKWY', 'HIGHWAY': 'HWY', 'TRAIL': 'TR', 'WAY': 'WAY', 'GATE': 'GATE',
         'PRIVATE': 'PVT', 'ACCESS': 'ACC', 'SAINT': 'ST', 'MOUNT': 'MT',
         'NORTH': 'N', 'SOUTH': 'S', 'EAST': 'E', 'WEST': 'W'}
INTERSECTION = re.compile(r'\s+(?:AT|&|AND|/|@)\s+')


def normalise(text):
    """Upper case, punctuation to spaces, one spelling for common street words and directions."""
    text = re.sub(r'\([^)]*\)', ' ', (text or '').upper())   # rider counts, (C) markers
    text = re.sub(r'\s+EFF:\s*\S+.*$', ' ', text)            # "Eff: 6/24/2024": effective date, not the place
    text = re.sub(r"['\u2019`]", '', text)        # SHIRLEY'S = SHIRLEYS: route books print both
    text = re.sub(r"[.,;:\"#]", ' ', text)
    return ' '.join(WORDS.get(w, w) for w in text.split())


def match_key(name, corner=None, role='STOP'):
    """The key two Runs must share exactly for a library position to be offered."""
    text = normalise(name)
    if not text:
        return None
    if role.startswith('SCHOOL_') or re.search(r'\bSCHOOL\b|\bACC\b', text):
        return f'SCHOOL:{text}'
    parts = INTERSECTION.split(text)
    parts = [p.strip() for p in parts if p.strip()]
    if len(parts) == 2:
        return f"INTERSECTION:{'|'.join(sorted(parts))}|{normalise(corner) or '-'}"
    if re.match(r'\d+[A-Z]?\s', text):
        return f'ADDRESS:{text}'
    return f'NAME:{text}'


def kind_of(key):
    return key.split(':', 1)[0]


def _authority(conn, version_id):
    return conn.execute(select(authority_operators.c.authority_id)
                        .join(trips, trips.c.authority_operator_id == authority_operators.c.id)
                        .join(trip_versions, trip_versions.c.trip_id == trips.c.id)
                        .where(trip_versions.c.id == version_id)).scalar()


def _arrival_dir(conn, version_id, stop_seq):
    """DIR of the last move before the stop in route order; the first stop takes the DIR it leaves in."""
    rows = conn.execute(select(version_steps.c.kind, version_stops.c.stop_seq, version_moves.c.direction)
                        .select_from(version_steps)
                        .outerjoin(version_stops, version_stops.c.step_id == version_steps.c.id)
                        .outerjoin(version_moves, version_moves.c.step_id == version_steps.c.id)
                        .where(version_steps.c.version_id == version_id)
                        .order_by(version_steps.c.step_seq)).all()
    at = next((i for i, r in enumerate(rows) if r.kind == 'STOP' and r.stop_seq == stop_seq), None)
    if at is None:
        return None
    before = [r.direction for r in rows[:at] if r.kind == 'MOVE' and r.direction]
    after = [r.direction for r in rows[at + 1:] if r.kind == 'MOVE' and r.direction]
    return (before[-1:] or after[:1] or [None])[0]


def _stops(conn, version_id):
    return conn.execute(select(version_points, version_stops.c.stop_seq, version_stops.c.name_raw,
                               version_stops.c.base_name, version_stops.c.corner)
                        .join(version_stops, version_stops.c.id == version_points.c.stop_id)
                        .where(version_points.c.version_id == version_id)).all()


def record_point(conn, version_id, point_id, now=None):
    """Put a person's confirmed position in the library, or retire this point's entry when it is no longer one."""
    now = now or utcnow()
    conn.execute(location_library.update().where(location_library.c.source_point_id == point_id,
                                                 location_library.c.retired_at.is_(None)).values(retired_at=now))
    row = next((r for r in _stops(conn, version_id) if r.id == point_id), None)
    if row is None or row.location_state != 'CONFIRMED' or row.selected_lon is None:
        return None
    decision = conn.execute(select(point_decisions).where(point_decisions.c.id == row.current_decision_id)).first()
    if decision is None or decision.action != 'CONFIRM':
        return None
    key = match_key(row.name_raw, row.corner, row.point_role)
    authority = _authority(conn, version_id)
    if key is None or authority is None:
        return None
    entry = new_id()
    conn.execute(location_library.insert().values(
        id=entry, authority_id=authority, kind=kind_of(key), match_key=key, name_raw=row.name_raw,
        role=row.point_role, lon=row.selected_lon, lat=row.selected_lat,
        approach_dir=_arrival_dir(conn, version_id, row.stop_seq), source_version_id=version_id,
        source_point_id=point_id, decision_id=decision.id, confirmed_by=decision.actor_id,
        confirmed_at=decision.decided_at, rule_version=RULE, created_at=now))
    return entry


def build(conn):
    """Fill the library from every position a person has confirmed so far. Safe to run again."""
    added = 0
    for p in conn.execute(select(version_points.c.id, version_points.c.version_id).where(
            version_points.c.location_state == 'CONFIRMED', version_points.c.stop_id.is_not(None))).all():
        if record_point(conn, p.version_id, p.id):
            added += 1
    return added


def lookup(conn, authority_id, key, exclude_version=None):
    q = select(location_library).where(location_library.c.authority_id == authority_id,
                                       location_library.c.match_key == key, location_library.c.retired_at.is_(None))
    if exclude_version:
        q = q.where(location_library.c.source_version_id != exclude_version)
    return conn.execute(q.order_by(location_library.c.confirmed_at.desc())).all()


def is_library(candidate):
    return candidate.source_type == 'INHERITED' and \
        json.loads(candidate.evidence_json or '{}').get('origin') == ORIGIN


def apply(conn, version_id, now=None):
    """Offer library positions as candidates on a draft's stops that a person has not confirmed yet.

    Entries at the same spot (within 1 m) are offered once; the arrival direction
    is shown so a different curb side is visible. Returns the points that got one.
    """
    from prototype.road_geometry import meters
    now = now or utcnow()
    authority = _authority(conn, version_id)
    if authority is None:
        return []
    v = conn.execute(select(trip_versions).where(trip_versions.c.id == version_id)).first()
    if v is None or v.content_state != 'DRAFT' or v.archived_at is not None:
        return []   # frozen and replaced versions are never changed
    revision = v.draft_revision
    touched = []
    for row in _stops(conn, version_id):
        if row.location_state == 'CONFIRMED':
            continue
        key = match_key(row.name_raw, row.corner, row.point_role)
        if key is None:
            continue
        existing = [c for c in conn.execute(select(point_candidates).where(point_candidates.c.point_id == row.id))]
        offered = {json.loads(c.evidence_json or '{}').get('entry_id') for c in existing if is_library(c)}
        places = [[c.lon, c.lat] for c in existing if is_library(c)]
        arrival = _arrival_dir(conn, version_id, row.stop_seq)
        added = False
        for entry in lookup(conn, authority, key, exclude_version=version_id):
            if entry.id in offered or any(meters([entry.lon, entry.lat], p) < 1 for p in places):
                continue
            places.append([entry.lon, entry.lat])
            conn.execute(point_candidates.insert().values(
                id=new_id(), version_id=version_id, point_id=row.id, lon=entry.lon, lat=entry.lat,
                source_type='INHERITED', label='lib', source_step_seq=row.step_seq,
                evidence_json=json.dumps(dict(origin=ORIGIN, entry_id=entry.id, match_key=key,
                                              source_version_id=entry.source_version_id,
                                              confirmed_at=entry.confirmed_at, approach_dir=entry.approach_dir,
                                              same_direction=bool(arrival) and entry.approach_dir == arrival)),
                inherited_decision_id=entry.decision_id, algorithm_version=RULE, input_revision=revision,
                created_at=now))
            added = True
        if added:
            touched.append(row.id)
            if row.location_state == 'UNLOCATED':
                conn.execute(version_points.update().where(version_points.c.id == row.id)
                             .values(location_state='HAS_CANDIDATES'))
    return touched


def preview_positions(conn, authority_code, runs):
    """Library positions for an upload preview, before anything is saved: {run: {stop seq: [places]}}.

    Called only after the upload's transport authority and company were checked. The library is per
    authority, as for a saved draft (apply). Positions at the same spot (within 1 m) are offered once.
    A hit is a candidate only: whether it fits this route book is checked separately.
    """
    from prototype.road_geometry import meters
    authority = conn.execute(select(transport_authorities.c.id)
                             .where(transport_authorities.c.code == authority_code)).scalar()
    if authority is None:
        return {}
    out = {}
    for run in runs:
        for stop in run.get('stops') or []:
            key = match_key(stop.get('raw') or stop.get('name'), stop.get('intersection_qualifier'))
            if key is None:
                continue
            places = []
            for entry in lookup(conn, authority, key):
                if any(meters([entry.lon, entry.lat], p['coordinates']) < 1 for p in places):
                    continue
                places.append(dict(coordinates=[entry.lon, entry.lat], entry_id=entry.id, match_key=key,
                                   approach_dir=entry.approach_dir, confirmed_at=str(entry.confirmed_at)))
            if places:
                out.setdefault(run.get('run'), {})[stop['seq']] = places
    return out
