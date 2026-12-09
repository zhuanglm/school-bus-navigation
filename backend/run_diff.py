"""Differences between the version in use and a newly uploaded Run (PRD 6.0 / 6.3).

Stops are aligned by their normalised match key (location_library.match_key)
in route order. Stops that cannot be paired one to one are listed as removed
and added: a guess is never shown as a move or a rename. Students appear only
as counts (total and met-at-bus by JK / SK), never by name (PRD 11).
"""
import difflib
import re

from sqlalchemy import select

from .db.schema import version_moves, version_points, version_steps, version_stops, version_students
from .location_library import match_key, normalise
from .student_view import parsed_summary, summary as student_summary

HEADER_FIELDS = ('description', 'frequency', 'h_stops', 'h_riders', 'h_start', 'h_end', 'h_distance', 'schools')


def _move(action, road, direction, dist):
    return dict(action=re.sub(r'\s+', ' ', (action or '').strip()).upper(), road=normalise(road),
                dir=(direction or '').strip().upper(), dist=(dist or '').strip())


def _shape(stops, legs):
    """Per stop: identity, time, students and the moves that lead to it (before) and away from it (after)."""
    out = []
    for i, s in enumerate(stops):
        out.append(dict(s, before=legs[i], after=legs[i + 1] if i + 1 < len(legs) else []))
    return out


def old_side(conn, version_id):
    rows = conn.execute(select(version_steps.c.kind, version_steps.c.step_seq, version_stops.c.stop_seq,
                               version_stops.c.id.label('stop_id'), version_stops.c.name_raw,
                               version_stops.c.base_name, version_stops.c.corner, version_stops.c.planned_time_raw,
                               version_moves.c.action_raw, version_moves.c.road_raw, version_moves.c.direction,
                               version_moves.c.distance_raw)
                        .select_from(version_steps)
                        .outerjoin(version_stops, version_stops.c.step_id == version_steps.c.id)
                        .outerjoin(version_moves, version_moves.c.step_id == version_steps.c.id)
                        .where(version_steps.c.version_id == version_id).order_by(version_steps.c.step_seq)).all()
    students = {}
    for r in conn.execute(select(version_students.c.stop_id, version_students.c.grade, version_students.c.curbside)
                          .where(version_students.c.version_id == version_id)):
        students.setdefault(r.stop_id, []).append((r.grade, r.curbside))
    points = {p.stop_id: p for p in conn.execute(select(version_points).where(
        version_points.c.version_id == version_id, version_points.c.stop_id.is_not(None)))}
    stops, legs, leg = [], [], []
    for r in rows:
        if r.kind == 'MOVE':
            leg.append(_move(r.action_raw, r.road_raw, r.direction, r.distance_raw))
            continue
        legs.append(leg)
        leg = []
        stops.append(dict(seq=r.stop_seq, name=r.name_raw, key=match_key(r.name_raw, r.corner),
                          time=r.planned_time_raw, students=student_summary(students.get(r.stop_id, [])),
                          point=points.get(r.stop_id)))
    legs.append(leg)
    return _shape(stops, legs)


def new_side(run):
    by_seq = {s['seq']: s for s in run.get('stops') or []}
    stops, legs, leg = [], [], []
    for step in run.get('steps') or []:
        if step.get('kind') == 'move':
            leg.append(_move(step.get('action'), step.get('road'), step.get('dir'), step.get('dist')))
            continue
        s = by_seq.get(step.get('seq'), {})
        legs.append(leg)
        leg = []
        name = s.get('raw') or s.get('name') or ''
        stops.append(dict(seq=s.get('seq'), name=name, key=match_key(name, s.get('intersection_qualifier')),
                          time=s.get('time'), students=parsed_summary(s.get('students'))))
    legs.append(leg)
    return _shape(stops, legs)


def _public(stop):
    return dict(seq=stop['seq'], name=stop['name'], time=stop['time'], students=stop['students'])


def diff(conn, active, header_old, run):
    """The difference list shown before the person keeps the version in use or updates it."""
    old, new = old_side(conn, active.id), new_side(run)
    rows, pairs = [], []
    matcher = difflib.SequenceMatcher(a=[s['key'] for s in old], b=[s['key'] for s in new], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            for a, b in zip(old[i1:i2], new[j1:j2]):
                changes = [field for field in ('time', 'students') if a[field] != b[field]]
                if a['before'] != b['before']:
                    changes.append('roads_before')
                rows.append(dict(status='changed' if changes else 'same', changes=changes, old=_public(a),
                                 new=_public(b), roads_before=dict(old=a['before'], new=b['before'])
                                 if 'roads_before' in changes else None))
                pairs.append((a, b, not changes and a['after'] == b['after']))
            continue
        for a in old[i1:i2]:
            rows.append(dict(status='removed', changes=[], old=_public(a), new=None))
        for b in new[j1:j2]:
            rows.append(dict(status='added', changes=[], old=None, new=_public(b)))
    header = [dict(field=f, old=header_old.get(f), new=run.get(f)) for f in HEADER_FIELDS
              if (header_old.get(f) or None) != (run.get(f) or None)]
    counts = {k: sum(1 for r in rows if r['status'] == k) for k in ('same', 'changed', 'added', 'removed')}
    return dict(active_version_id=active.id, active_version_no=active.version_no, header=header, stops=rows,
                counts=counts), pairs
