"""Standalone GPX 1.1 export of one approved Run version (validation script, not the download feature).

Output per docs/GPX-EXPORT.md: standard metadata, one wpt per stop ("01 cleaned name") and one trk with the
approved road geometry, navigation bridges included. No rte, no custom extensions, no school-bus fields,
no student data. Nothing is re-routed, re-located or re-approved; a missing stop or leg refuses the export.

Reads the database read-only (SQLite mode=ro, query_only). stdout is the GPX; diagnostics and the suggested
file name go to stderr. A service-account read is not a user's download permission: do not expose this script.
"""
import argparse
from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
import re
import sqlite3
import sys
import xml.etree.ElementTree as ET
try:
    from zoneinfo import ZoneInfo
except ImportError:  # pragma: no cover - Python < 3.9
    ZoneInfo = None

GPX = 'http://www.topografix.com/GPX/1/1'
ET.register_namespace('', GPX)
DIGITS = 7                # decimal places of every exported coordinate
JOIN_M = 0.05             # adjacent legs may differ by rounding only; more is a real gap
SCHEDULE_TZ = 'America/Toronto'
# The rider count and crossing mark printed after a stop name, as the parser configs split them off
# (stop_name.load_regex). Only this trailing form is removed: house numbers, road numbers, NW/SE stay.
RIDER_SUFFIX = re.compile(r'\s*\(\d+\)\s*(?:\(C\))?\s*$')


class Refused(ValueError):
    """The version cannot be exported as a complete route; the message says what is missing."""


def metres(a, b):
    x1, y1, x2, y2 = map(math.radians, [*a, *b])
    h = math.sin((y2 - y1) / 2) ** 2 + math.cos(y1) * math.cos(y2) * math.sin((x2 - x1) / 2) ** 2
    return 6371008.8 * 2 * math.asin(min(1, math.sqrt(h)))


def coord(value, where):
    if not isinstance(value, (list, tuple)) or len(value) != 2 or any(
            isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in value):
        raise Refused(f'invalid_coordinate: {where}')
    lon, lat = value
    if not -180 <= lon < 180 or not -90 <= lat <= 90:
        raise Refused(f'invalid_coordinate: {where}')
    return [float(lon), float(lat)]


def rounded(point):
    return [round(point[0], DIGITS), round(point[1], DIGITS)]


def fmt(x):
    return f'{x:.{DIGITS}f}'


def clean_name(name, seq):
    """The stop name without the rider count; refuses rather than guessing when nothing usable is left."""
    text = ' '.join(RIDER_SUFFIX.sub('', name or '').split())
    if not text:
        raise Refused(f'stop_name_missing: stop {seq}')
    return text


def read_version(database, version_id):
    uri = Path(database).resolve().as_uri() + '?mode=ro'
    c = sqlite3.connect(uri, uri=True)
    try:
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA query_only=ON')
        row = c.execute('''SELECT v.id, v.version_no, v.content_state, v.lifecycle_state, v.approved_at,
                                  v.effective_from, t.full_run, t.main_route
                           FROM trip_versions v JOIN trips t ON t.id = v.trip_id WHERE v.id = ?''',
                        (version_id,)).fetchone()
        if row is None:
            raise Refused('version_not_found')
        if row['content_state'] != 'FROZEN' or row['lifecycle_state'] not in ('ACTIVE', 'PENDING_EFFECTIVE') \
                or not row['approved_at']:
            raise Refused('approved_version_required')
        data = dict(row)
        data['stops'] = [dict(r) for r in c.execute(
            '''SELECT s.stop_seq seq, s.base_name name, p.id point_id, p.location_state,
                      p.selected_lon, p.selected_lat, p.auto_lon, p.auto_lat
               FROM version_stops s LEFT JOIN version_points p ON p.stop_id = s.id AND p.version_id = s.version_id
               WHERE s.version_id = ? ORDER BY s.stop_seq''', (version_id,))]
        data['legs'] = [dict(r) for r in c.execute(
            '''SELECT seq, from_point_id, to_point_id, geometry_json FROM nav_ready_segments
               WHERE version_id = ? ORDER BY seq''', (version_id,))]
        return data
    finally:
        c.close()


def status(data, today=None):
    """(label for name/desc, file-name part) for the version's state; exporting never activates anything."""
    if data['lifecycle_state'] == 'ACTIVE':
        return 'ACTIVE', ''
    effective = data.get('effective_from')
    if today is None:
        today = datetime.now(ZoneInfo(SCHEDULE_TZ)).date() if ZoneInfo else date.today()
    if effective and date.fromisoformat(effective) > today:
        return f'NOT YET EFFECTIVE / 未生效 - effective {effective} ({SCHEDULE_TZ})', f'-not-effective-{effective}'
    return 'NOT ACTIVATED / 待启用' + (f' - effective {effective} ({SCHEDULE_TZ})' if effective else ''), \
        '-not-activated' + (f'-{effective}' if effective else '')


def file_name(data, today=None):
    stem = f"{data['main_route']}-{data['full_run']}-v{data['version_no']}{status(data, today)[1]}-full.gpx"
    return re.sub(r'[^A-Za-z0-9._-]+', '_', stem)


def stops_of(data):
    stops = data['stops']
    if len(stops) < 2:
        raise Refused('incomplete_run: fewer than two stops')
    if [s['seq'] for s in stops] != list(range(1, len(stops) + 1)):
        raise Refused('incomplete_run: stop numbers are not 1..n once each')
    out = []
    for s in stops:
        if s['point_id'] is None:
            raise Refused(f"stop_without_point: stop {s['seq']}")
        confirmed = s['location_state'] == 'CONFIRMED'
        pos = [s['selected_lon'], s['selected_lat']] if confirmed else [s['auto_lon'], s['auto_lat']]
        if None in pos:
            raise Refused(f"stop_without_position: stop {s['seq']}")
        out.append(dict(seq=s['seq'], name=clean_name(s['name'], s['seq']), point_id=s['point_id'],
                        position=coord(pos, f"stop {s['seq']}")))
    return out


def track_of(stops, legs):
    """The whole route as one ordered list of points; refuses on a missing, duplicated or broken leg."""
    seqs = [leg['seq'] for leg in legs]
    if len(seqs) != len(set(seqs)):
        raise Refused('duplicate_leg_rows')
    if seqs != list(range(1, len(stops))):
        missing = sorted(set(range(1, len(stops))) - set(seqs))
        raise Refused('missing_leg: ' + ', '.join(f'stop {n} -> {n + 1}' for n in missing) if missing
                      else 'leg_order_mismatch')
    track = []
    for leg, a, b in zip(legs, stops, stops[1:]):
        where = f"stop {a['seq']} -> {b['seq']}"
        if leg['from_point_id'] != a['point_id'] or leg['to_point_id'] != b['point_id']:
            raise Refused(f'leg_order_mismatch: {where}')
        try:
            raw = json.loads(leg['geometry_json'] or 'null') or []
        except (json.JSONDecodeError, TypeError):
            raise Refused(f'invalid_leg_geometry: {where}') from None
        if not isinstance(raw, list):
            raise Refused(f'invalid_leg_geometry: {where}')
        points = []
        for p in raw:   # only adjacent repeats are merged; loops and revisits keep their order
            p = coord(p, where)
            if not points or points[-1] != p:
                points.append(p)
        if len(points) < 2:
            raise Refused(f'missing_leg_geometry: {where}')
        encoded = [coord(rounded(p), where) for p in points]
        if len(set(tuple(p) for p in encoded)) < 2:
            raise Refused(f'degenerate_rounded_geometry: {where}')
        if track:
            if metres(track[-1], points[0]) > JOIN_M or metres(rounded(track[-1]), rounded(points[0])) > JOIN_M:
                raise Refused(f'disconnected_legs: at stop {a["seq"]}')
            points = points[1:]
        track.extend(points)
    out = []
    for p in map(rounded, track):
        if not out or out[-1] != p:
            out.append(p)
    return out


def element(parent, name, text=None, **attrs):
    node = ET.SubElement(parent, f'{{{GPX}}}{name}', attrs)
    if text is not None:
        node.text = str(text)
    return node


def build_gpx(data, now=None, today=None):
    stops = stops_of(data)
    track = track_of(stops, data['legs'])
    label, _ = status(data, today)
    title = f"{data['main_route']} {data['full_run']} v{data['version_no']}"
    if label != 'ACTIVE':
        title += f' ({label})'
    root = ET.Element(f'{{{GPX}}}gpx', version='1.1', creator='School Bus Navigation')
    meta = element(root, 'metadata')
    element(meta, 'name', title)
    element(meta, 'desc', f'Approved route, version {data["version_no"]}, state: {label}. Follow the track; '
                          'stops are numbered in order. Check that this is the current version before driving.')
    element(meta, 'time', (now or datetime.now(timezone.utc)).strftime('%Y-%m-%dT%H:%M:%SZ'))
    every = track + [rounded(s['position']) for s in stops]
    element(meta, 'bounds', minlat=fmt(min(p[1] for p in every)), minlon=fmt(min(p[0] for p in every)),
            maxlat=fmt(max(p[1] for p in every)), maxlon=fmt(max(p[0] for p in every)))
    width = max(2, len(str(len(stops))))
    for s in stops:
        lon, lat = rounded(s['position'])
        element(element(root, 'wpt', lat=fmt(lat), lon=fmt(lon)), 'name', f"{s['seq']:0{width}d} {s['name']}")
    trk = element(root, 'trk')
    element(trk, 'name', title)
    seg = element(trk, 'trkseg')
    for lon, lat in track:
        element(seg, 'trkpt', lat=fmt(lat), lon=fmt(lon))
    ET.indent(root, space='  ')
    return ET.tostring(root, encoding='utf-8', xml_declaration=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--database', required=True)
    parser.add_argument('--version-id', required=True)
    args = parser.parse_args()
    try:
        data = read_version(args.database, args.version_id)
        payload = build_gpx(data)
    except (Refused, sqlite3.Error) as e:
        print(f'GPX export refused: {e}', file=sys.stderr)
        return 1
    print(f'suggested file name: {file_name(data)}', file=sys.stderr)
    sys.stdout.buffer.write(payload)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
