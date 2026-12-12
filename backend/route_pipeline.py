"""The one locate-and-route pipeline behind every map and route the app shows.

Upload preview, the server import command and the recheck worker all call
build_route(); saved, approved and active versions show what the recheck
stored. Nothing else runs RoadMap.build (tests/test_route_pipeline.py guards
this), so a stop is placed and a leg is routed the same way everywhere.

A stop's position, in this order (PRD 8.1):
  1. selected   - chosen by a person on this version (draft choice or confirmation)
  2. carried    - unchanged from the version in use, where a person confirmed it
  3. library    - confirmed by a person on another Run of the same authority
  4. candidate  - this Run's own single map / route-book candidate
Without any of these the map builder locates the stop itself (address,
intersection, school access, route-book inference).

A fixed position is attached to the stop's route-book roads when it lies on
one (within ATTACH_M) and legs are routed through it; it is never moved. When
it is on none of them it stays shown, with the reason, and the legs next to
it are reported instead of hiding the position.
"""
ATTACH_M = 50          # a stop further than this from its route-book road is not on that road
SOURCES = ('selected', 'carried', 'library', 'candidate')


def choose(**by_source):
    """{seq: position} per source -> one position per stop, by SOURCES order. A position is a dict with coordinates."""
    out = {}
    for source in reversed(SOURCES):
        for seq, position in (by_source.get(source) or {}).items():
            if position:
                out[seq] = dict(position, source=source)
    return out


def _fix(roads, positions):
    original = roads.locate

    def locate(stop, access_roads=(), approach_roads=()):
        found = original(stop, access_roads, approach_roads)
        position = positions.get(stop['seq'])
        if position is None:
            return found
        point = position['coordinates']
        base = dict(status='fixed_position', reference_status='fixed', source=position['source'],
                    selected=point, original_location=found,
                    **{k: v for k, v in position.items() if k not in ('coordinates', 'source')})
        options = [found.get('access_road'), *(roads.road(r) for r in access_roads), *approach_roads]
        for road in dict.fromkeys(r for r in options if r):
            hit = roads.attach(point, road, max_offset=ATTACH_M)
            if hit:
                return dict(base, node=hit[0], coordinates=hit[1], road=road, offset_m=round(hit[2], 1))
        return dict(base, coordinates=point, reason='point_not_on_route_book_road',
                    roads=[r for r in options if r])
    roads.locate = locate


def build_route(roads, run, positions=None):
    """Locate every stop and route every leg of run (in place). positions: {seq: dict(coordinates, source, ...)}."""
    if positions:
        _fix(roads, positions)
    try:
        roads.build(run)
    finally:
        if positions:
            del roads.locate   # back to the class method
    stops = {s['seq']: s for s in run['stops']}
    for seq in positions or {}:   # the builder must never have moved a fixed position
        if seq in stops:
            assert stops[seq]['map'].get('reference_status') == 'fixed', seq
    return run


def build_maps(parsed, positions=None, folder=None):
    """Every Run of a parse result through build_route, on one road snapshot. positions: {run label: {seq: ...}}."""
    import os
    from .map_builder import RoadMap
    folder = folder or os.environ.get('MAP_DATA_DIR')
    if not folder:
        return
    roads = RoadMap(folder)
    for run in parsed['runs']:
        if run.get('error') or run.get('status') == 'parse_failed':
            continue
        fixed = (positions or {}).get(run.get('run')) or {}
        build_route(roads, run, {int(seq): p for seq, p in fixed.items()})   # JSON keys arrive as text


# --- Where the positions of a preview come from (server side, after the organisation check) ---

def preview_positions(conn, actor, authority_operator_id, authority_code, header, runs):
    """{run label: {seq: position}} for an upload that has not been saved: carried and library positions.

    carried: the baseline a save would compare with (version in use, else approved and waiting, else the
    person's own draft), only where the person may read it; stops the comparison finds unchanged keep the
    position a person confirmed there. library: the authority's confirmed-location library.
    """
    from .location_library import preview_positions as library_positions
    from .store import preview_baseline
    library = library_positions(conn, authority_code, runs)
    out = {}
    for run in runs:
        if run.get('status') == 'parse_failed':
            continue
        carried = {}
        baseline = preview_baseline(conn, actor, authority_operator_id, header, run)
        if baseline is not None:
            from .run_diff import diff
            _, pairs = diff(conn, baseline, {}, run)   # place-only match: no student data needed
            for old, new, unchanged in pairs:
                point = old.get('point')
                if unchanged and point is not None and point.location_state == 'CONFIRMED' \
                        and point.selected_lon is not None:
                    carried[new['seq']] = dict(coordinates=[point.selected_lon, point.selected_lat],
                                               base_version_id=baseline.id)
        hits = {}
        for seq, places in (library.get(run.get('run')) or {}).items():
            if len(places) == 1:
                hits[seq] = dict(places[0])
        chosen = choose(carried=carried, library=hits)
        if chosen:
            out[run.get('run')] = chosen
    return out


def library_choices(conn, authority_code, runs):
    """Stops with several different library positions: listed for a person, none is picked."""
    from .location_library import preview_positions as library_positions
    return {label: {seq: places for seq, places in stops.items() if len(places) > 1}
            for label, stops in library_positions(conn, authority_code, runs).items()}


def authority_operator(conn, authority_code, operator_code):
    from sqlalchemy import select
    from .db.schema import authority_operators, operators, transport_authorities
    return conn.execute(select(authority_operators.c.id)
                        .join(transport_authorities, transport_authorities.c.id == authority_operators.c.authority_id)
                        .join(operators, operators.c.id == authority_operators.c.operator_id)
                        .where(transport_authorities.c.code == authority_code,
                               operators.c.code == operator_code)).scalar()


def preview_inputs(engine, actor, authority_code, operator_code, parsed):
    """Positions and library choices for an upload preview, read-only. Called after the organisation check."""
    runs = [r for r in parsed.get('runs') or [] if r.get('status') != 'parse_failed']
    with engine.connect() as conn:
        ao = authority_operator(conn, authority_code, operator_code)
        positions = preview_positions(conn, actor, ao, authority_code, parsed.get('header'), runs) if ao else {}
        choices = library_choices(conn, authority_code, runs)
    return positions, choices


def mark_library_choices(parsed, choices):
    for run in parsed.get('runs') or []:
        for stop in run.get('stops') or []:
            places = (choices.get(run.get('run')) or {}).get(stop['seq'])
            if places and isinstance(stop.get('map'), dict):
                stop['map']['library_candidates'] = places


def same_place(steps):
    """{follower stop seq: leader stop seq} for stops with no move between them (PRD 7.4.5).

    A leader is the first stop of such a group; every later stop of the group follows its position.
    """
    out, leader, previous = {}, None, None
    for step in steps:
        if step['kind'] == 'move':
            previous = None
            continue
        if previous is not None:
            out[step['seq']] = leader
        else:
            leader = step['seq']
        previous = step['seq']
    return out
