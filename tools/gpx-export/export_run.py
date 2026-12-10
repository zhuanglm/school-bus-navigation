"""EXPLORATORY PROTOTYPE ONLY: not the reviewed export implementation.

See README.md and docs/GPX-EXPORT.md before use. In particular this old proof
still emits rte, does not sanitize student counts in names, and lacks the final
privacy, frozen-snapshot and effective-date gates. Do not distribute its output.

Read-only GPX 1.1 export proof. Only approved active/pending versions; no student tables or note payloads.

Run on the data host as the service account; stdout is the GPX, diagnostics go to stderr.
No HTTP endpoint, database writes, routing or public upload is performed.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sqlite3
import sys
import xml.etree.ElementTree as ET

GPX = 'http://www.topografix.com/GPX/1/1'
SN = 'urn:school-bus-navigation:gpx:1'
ET.register_namespace('', GPX)
ET.register_namespace('sn', SN)


def metres(a, b):
    x1, y1, x2, y2 = map(math.radians, [*a, *b])
    h = math.sin((y2-y1)/2)**2 + math.cos(y1)*math.cos(y2)*math.sin((x2-x1)/2)**2
    return 6371008.8 * 2 * math.asin(min(1, math.sqrt(h)))


def coord(value):
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        raise ValueError('invalid_coordinate')
    lon, lat = value
    if any(isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x) for x in value):
        raise ValueError('invalid_coordinate')
    if not -180 <= lon < 180 or not -90 <= lat <= 90:
        raise ValueError('invalid_coordinate')
    return [lon, lat]


def read_version(database, version_id):
    uri = Path(database).resolve().as_uri() + '?mode=ro'
    with sqlite3.connect(uri, uri=True) as c:
        c.row_factory = sqlite3.Row
        c.execute('PRAGMA query_only=ON')
        row = c.execute('''SELECT v.id,v.version_no,v.content_state,v.lifecycle_state,v.approved_at,
                           v.body_group_confirmed,v.wheelchair_confirmed,t.full_run,t.main_route,y.code school_year
                           FROM trip_versions v JOIN trips t ON t.id=v.trip_id
                           JOIN school_years y ON y.id=t.school_year_id WHERE v.id=?''', (version_id,)).fetchone()
        if row is None:
            raise ValueError('version_not_found')
        if row['content_state'] != 'FROZEN' or row['lifecycle_state'] not in ('ACTIVE', 'PENDING_EFFECTIVE') or not row['approved_at']:
            raise ValueError('approved_version_required')
        result = dict(row)
        result['stops'] = []
        for s in c.execute('''SELECT s.stop_seq,s.base_name,s.planned_time_raw,p.id point_id,p.point_role,
                              p.location_state,p.selected_lon,p.selected_lat,p.auto_lon,p.auto_lat
                              FROM version_stops s JOIN version_points p ON p.stop_id=s.id
                              WHERE s.version_id=? ORDER BY s.stop_seq''', (version_id,)):
            pos = [s['selected_lon'], s['selected_lat']] if s['location_state'] == 'CONFIRMED' else [s['auto_lon'], s['auto_lat']]
            result['stops'].append(dict(seq=s['stop_seq'], name=s['base_name'], planned_time=s['planned_time_raw'],
                                        point_id=s['point_id'], role=s['point_role'], position=coord(pos)))
        result['legs'] = []
        for n in c.execute('''SELECT n.seq,n.from_point_id,n.to_point_id,n.geometry_json,s.step_from,s.step_to,s.edges_json
                              FROM nav_ready_segments n JOIN version_segments s ON s.version_id=n.version_id
                              AND s.from_point_id=n.from_point_id AND s.to_point_id=n.to_point_id
                              WHERE n.version_id=? ORDER BY n.seq''', (version_id,)):
            edges = json.loads(n['edges_json'] or '{}')
            instructions = [dict(m) for m in c.execute('''SELECT st.step_seq,m.action,m.road_raw road,m.direction,m.distance_raw distance
                                                         FROM version_moves m JOIN version_steps st ON st.id=m.step_id
                                                         WHERE m.version_id=? AND st.step_seq>? AND st.step_seq<? ORDER BY st.step_seq''',
                                                        (version_id, n['step_from'], n['step_to']))]
            bridge = edges.get('bridge')
            result['legs'].append(dict(seq=n['seq'], from_id=n['from_point_id'], to_id=n['to_point_id'],
                                       geometry=json.loads(n['geometry_json'] or 'null'), instructions=instructions,
                                       bridged=bool(bridge)))
        return result


def element(parent, name, text=None, ns=GPX, **attrs):
    node = ET.SubElement(parent, f'{{{ns}}}{name}', {k: str(v) for k,v in attrs.items()})
    if text is not None:
        node.text = str(text)
    return node


def ext(parent):
    return element(parent, 'extensions')


def info(parent, name, text):
    if text is not None:
        return element(parent, name, text, ns=SN)


def position(parent, tag, point):
    lon, lat = coord(point)
    return element(parent, tag, lat=f'{lat:.8f}', lon=f'{lon:.8f}')


def build_gpx(data):
    stops, legs = data['stops'], data['legs']
    if len(stops) < 2 or [s['seq'] for s in stops] != list(range(1,len(stops)+1)) or len(legs) != len(stops)-1:
        raise ValueError('incomplete_run')
    track, ranges = [], []
    for i, leg in enumerate(legs):
        if leg['seq'] != i+1 or leg['from_id'] != stops[i]['point_id'] or leg['to_id'] != stops[i+1]['point_id']:
            raise ValueError('leg_order_mismatch')
        points = [coord(p) for p in leg['geometry'] or []]
        if len(points) < 2:
            raise ValueError('missing_leg_geometry')
        if track and metres(track[-1], points[0]) > 1:
            raise ValueError('disconnected_leg_geometry')
        # Preserve traversal order, loops and repeated locations. Only adjacent identical vertices are merged.
        first = len(track)-1 if track and track[-1] == points[0] else len(track)
        for point in points:
            if not track or track[-1] != point:
                track.append(point)
        ranges.append((first, len(track)-1))
    name = f"{data['main_route']} {data['full_run']} v{data['version_no']}"
    root = ET.Element(f'{{{GPX}}}gpx', version='1.1', creator='School Bus Navigation GPX Proof 1')
    meta = element(root, 'metadata')
    element(meta, 'name', name)
    element(meta, 'desc', 'Approved planned geometry and ordered stops. Follow the track; importing software may recalculate a route. Not a GPS recording.')
    element(meta, 'time', datetime.now(timezone.utc).isoformat().replace('+00:00','Z'))
    lon = [p[0] for p in track]; lat = [p[1] for p in track]
    element(meta,'bounds',minlat=f'{min(lat):.8f}',minlon=f'{min(lon):.8f}',maxlat=f'{max(lat):.8f}',maxlon=f'{max(lon):.8f}')
    mx=ext(meta)
    for key in ('id','version_no','full_run','main_route','school_year','lifecycle_state','approved_at','body_group_confirmed','wheelchair_confirmed'):
        info(mx,key,data.get(key))
    info(mx,'schedule_timezone','America/Toronto')
    info(mx,'profile','school-bus-gpx-1')
    info(mx,'geometry_sha256',hashlib.sha256(json.dumps(track,separators=(',',':')).encode()).hexdigest())
    for stop in stops:
        w=position(root,'wpt',stop['position'])
        element(w,'name',f"{stop['seq']:02d} {stop['name']}")
        element(w,'desc',f"Planned stop {stop['seq']}; schedule {stop.get('planned_time') or 'not supplied'} (local time).")
        element(w,'type','school-bus-stop')
        sx=ext(w);info(sx,'stop_sequence',stop['seq']);info(sx,'role',stop['role']);info(sx,'planned_local_time',stop.get('planned_time'))
    route=element(root,'rte');element(route,'name',name+' - ordered stops');element(route,'desc','Stop order only. The track contains the full road geometry; recalculating this route may change its roads.')
    for stop in stops:
        rp=position(route,'rtept',stop['position']);element(rp,'name',f"{stop['seq']:02d} {stop['name']}")
        element(rp,'type','school-bus-stop');rx=ext(rp);info(rx,'stop_sequence',stop['seq'])
    trk=element(root,'trk');element(trk,'name',name+' - approved road track');element(trk,'type','planned-driving')
    tx=ext(trk)
    for leg,(first,last) in zip(legs,ranges):
        lx=element(tx,'leg',ns=SN,sequence=leg['seq'],from_stop=leg['seq'],to_stop=leg['seq']+1,
                   first_track_index=first,last_track_index=last,bridged=str(leg['bridged']).lower())
        for step in leg['instructions']:
            ix=element(lx,'instruction',ns=SN,step=step['step_seq'])
            for key in ('action','road','direction','distance'):
                info(ix,key,step.get(key))
    ts=element(trk,'trkseg')
    for point in track:
        position(ts,'trkpt',point)
    ET.indent(root,space='  ')
    return ET.tostring(root,encoding='utf-8',xml_declaration=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',required=True)
    parser.add_argument('--version-id',required=True)
    args=parser.parse_args()
    try:
        payload=build_gpx(read_version(args.database,args.version_id))
    except (ValueError,sqlite3.Error,TypeError) as e:
        print('GPX export refused: '+str(e),file=sys.stderr)
        return 1
    sys.stdout.buffer.write(payload)
    return 0


if __name__=='__main__':
    raise SystemExit(main())
