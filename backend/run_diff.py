"""Differences between the version in use and a newly uploaded Run (PRD 6.0 / 6.3).

Stops are aligned by their normalised match key (location_library.match_key)
in route order. Stops that cannot be paired one to one are listed as removed
and added: a guess is never shown as a move or a rename. Students appear only
as counts (total and met-at-bus by JK / SK), never by name (PRD 11).
"""
import difflib
import re

from sqlalchemy import select

from .db.schema import (schools, version_moves, version_points, version_steps, version_stops, version_student_notes,
                        version_students)
from .location_library import match_key, normalise
from .student_view import MET_AT_BUS, PATROL, parsed_summary, summary as student_summary

HEADER_FIELDS = ('description', 'frequency', 'h_stops', 'h_riders', 'h_start', 'h_end', 'h_distance', 'schools')
# Every label stop_changes can give; the upload page must have text for each in every language.
CHANGE_LABELS = ('time', 'students', 'met_at_bus', 'student_list', 'student_details', 'roads_before')


def _move(action, road, direction, dist):
    return dict(action=re.sub(r'\s+', ' ', (action or '').strip()).upper(), road=normalise(road),
                dir=(direction or '').strip().upper(), dist=(dist or '').strip())


def _metres(dist):
    """A printed distance as (metres, rounding half-unit), or None. '0.39 km' -> (390, 5); '388.72 m' -> (388.72, 0.005)."""
    m = re.fullmatch(r'([\d.]+)\s*(m|km)', (dist or '').strip().lower())
    if not m:
        return None
    try:
        value = float(m.group(1))
    except ValueError:
        return None
    scale = 1000 if m.group(2) == 'km' else 1
    decimals = len(m.group(1).split('.')[1]) if '.' in m.group(1) else 0
    return value * scale, 0.5 * 10 ** -decimals * scale


def _same_distance(a, b):
    # Formats print the same distance differently (Voyago '388.72 m', BusPlanner '0.39 km'):
    # equal when they agree within what each one's rounding allows.
    if a == b:
        return True
    ma, mb = _metres(a), _metres(b)
    return bool(ma and mb) and abs(ma[0] - mb[0]) <= ma[1] + mb[1] + 1e-6


def same_leg(a, b):
    return len(a) == len(b) and all(
        x['action'] == y['action'] and x['road'] == y['road'] and x['dir'] == y['dir']
        and _same_distance(x['dist'], y['dist']) for x, y in zip(a, b))


def _shape(stops, legs):
    """Per stop: identity, time, students and the moves that lead to it (before) and away from it (after)."""
    out = []
    for i, s in enumerate(stops):
        out.append(dict(s, before=legs[i], after=legs[i + 1] if i + 1 < len(legs) else []))
    return out


def _who(name, grade, school):
    return (normalise(name), (grade or '').strip().upper(), (school or '').strip().upper())


def _students_key(items):
    """Compared on the server only: who rides (name, grade, school) and their arrangements (marks, notes).

    Only the result of the comparison leaves the server, never the values (PRD 11).
    """
    return (sorted(i[0] for i in items), sorted(i for i in items))


def old_side(conn, version_id, cipher=None):
    rows = conn.execute(select(version_steps.c.kind, version_steps.c.step_seq, version_stops.c.stop_seq,
                               version_stops.c.id.label('stop_id'), version_stops.c.name_raw,
                               version_stops.c.base_name, version_stops.c.corner, version_stops.c.planned_time_raw,
                               version_moves.c.action_raw, version_moves.c.road_raw, version_moves.c.direction,
                               version_moves.c.distance_raw)
                        .select_from(version_steps)
                        .outerjoin(version_stops, version_stops.c.step_id == version_steps.c.id)
                        .outerjoin(version_moves, version_moves.c.step_id == version_steps.c.id)
                        .where(version_steps.c.version_id == version_id).order_by(version_steps.c.step_seq)).all()
    students, people = {}, {}
    notes = {n.student_id: n for n in conn.execute(select(version_student_notes).where(
        version_student_notes.c.version_id == version_id))} if cipher else {}
    for r in conn.execute(select(version_students, schools.c.code.label('school_code'))
                          .outerjoin(schools, schools.c.id == version_students.c.school_id)
                          .where(version_students.c.version_id == version_id)):
        students.setdefault(r.stop_id, []).append((r.grade, r.curbside))
        if cipher is not None:
            person = cipher.decrypt_json(r.enc_payload, cipher.context('version_students', 'enc_payload', r.id,
                                                                       version_id))
            note = notes.get(r.id)
            body = cipher.decrypt_json(note.enc_note, cipher.context('version_student_notes', 'enc_note', note.id,
                                                                     version_id)) if note else {}
            people.setdefault(r.stop_id, []).append((_who(person.get('name'), r.grade, r.school_code),
                                                     bool(r.curbside), bool(r.patrol),
                                                     tuple(body.get('notes') or [])))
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
                          people=_students_key(people.get(r.stop_id, [])) if cipher is not None else None,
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
        flags = lambda st, marks: any(f in marks for f in st.get('flags') or [])  # noqa: E731
        people = [(_who(st.get('name'), st.get('grade'), st.get('school')), flags(st, MET_AT_BUS), flags(st, PATROL),
                   tuple(st.get('notes') or [])) for st in s.get('students') or []]
        stops.append(dict(seq=s.get('seq'), name=name, key=match_key(name, s.get('intersection_qualifier')),
                          time=s.get('time'), students=parsed_summary(s.get('students')),
                          people=_students_key(people)))
    legs.append(leg)
    return _shape(stops, legs)


def stop_changes(a, b):
    """What changed at a stop that is in both versions, as labels only (never names or notes)."""
    changes = ['time'] if a['time'] != b['time'] else []
    if a['students'] != b['students']:
        # Same number of riders but different met-at-bus counts: say exactly that.
        changes.append('students' if a['students']['total'] != b['students']['total'] else 'met_at_bus')
    if not {'students', 'met_at_bus'} & set(changes) and a['people'] is not None and a['people'] != b['people']:
        # Same counts, different riders or arrangements: say so without saying who or what.
        changes.append('student_list' if a['people'][0] != b['people'][0] else 'student_details')
    if not same_leg(a['before'], b['before']):
        changes.append('roads_before')
    return changes


def _public(stop):
    return dict(seq=stop['seq'], name=stop['name'], time=stop['time'], students=stop['students'])


def diff(conn, active, header_old, run, cipher=None):
    """The difference list shown before the person keeps the baseline or updates it.

    Pairs come back with a flag: same place (name, corner, roads before and after), which is what lets an
    update draft keep the position a person confirmed. Time or student changes do not move a stop.
    """
    old, new = old_side(conn, active.id, cipher), new_side(run)
    rows, pairs = [], []
    matcher = difflib.SequenceMatcher(a=[s['key'] for s in old], b=[s['key'] for s in new], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == 'equal':
            for a, b in zip(old[i1:i2], new[j1:j2]):
                changes = stop_changes(a, b)
                rows.append(dict(status='changed' if changes else 'same', changes=changes, old=_public(a),
                                 new=_public(b), roads_before=dict(old=a['before'], new=b['before'])
                                 if 'roads_before' in changes else None))
                pairs.append((a, b, same_leg(a['before'], b['before']) and same_leg(a['after'], b['after'])))
            continue
        for a in old[i1:i2]:
            rows.append(dict(status='removed', changes=[], old=_public(a), new=None))
        for b in new[j1:j2]:
            rows.append(dict(status='added', changes=[], old=None, new=_public(b)))
    header = [dict(field=f, old=header_old.get(f), new=run.get(f)) for f in HEADER_FIELDS
              if (header_old.get(f) or None) != (run.get(f) or None)]
    if cipher is not None:
        # Run comments may name a student: compared here, only the counts leave the server (PRD 11).
        from .store import run_notes
        before, after = run_notes(conn, cipher, active.id), list(run.get('comments') or [])
        if before != after:
            header.append(dict(field='run_notes', old=len(before), new=len(after), hidden=True))
    counts = {k: sum(1 for r in rows if r['status'] == k) for k in ('same', 'changed', 'added', 'removed')}
    return dict(active_version_id=active.id, active_version_no=active.version_no, header=header, stops=rows,
                counts=counts), pairs
