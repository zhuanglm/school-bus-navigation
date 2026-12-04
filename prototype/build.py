"""Reproduce the seven-stop feasibility scenario using private configuration and OSM snapshots.

Geometry is a review candidate, not an approved school-bus routing engine.
"""
import os
import collections
import csv
import heapq
import json
import math
from pathlib import Path
from urllib.parse import urlencode

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get('SCHOOL_NAV_DATA_DIR', ROOT / 'data'))
scenario = json.loads((DATA / 'scenario.json').read_text())
OUT = Path(os.environ.get('SCHOOL_NAV_OUTPUT_DIR', ROOT / 'output'))
OUT.mkdir(exist_ok=True)
raw = json.loads((DATA / 'osm-roads.json').read_text())
nodes = {x['id']: x for x in raw['elements'] if x['type'] == 'node'}
ways = [x for x in raw['elements'] if x['type'] == 'way']
roads = collections.defaultdict(set)
edges = collections.defaultdict(list)

def xy(n):
    return [nodes[n]['lon'], nodes[n]['lat']]

def meters(a, b):
    lon1, lat1, lon2, lat2 = map(math.radians, [*a, *b])
    return 6371008.8 * 2 * math.asin(min(1, math.sqrt(math.sin((lat2-lat1)/2)**2 + math.cos(lat1)*math.cos(lat2)*math.sin((lon2-lon1)/2)**2)))

for w in ways:
    t = w.get('tags', {})
    name = t.get('name', '')
    if t.get('highway') in {'footway', 'path', 'cycleway', 'steps', 'construction', 'proposed'}:
        continue
    roads[name].update(w['nodes'])
    for a, b in zip(w['nodes'], w['nodes'][1:]):
        length = meters(xy(a), xy(b))
        # Preserve OSM one-way direction. Other legal/bus restrictions need review.
        if t.get('oneway') != '-1':
            edges[a].append((b, length, name, w['id']))
        if t.get('oneway') not in {'yes', '1', 'true'}:
            edges[b].append((a, length, name, w['id']))

def intersection(a, b):
    return sorted(roads[a] & roads[b])

def path(start, end, allowed):
    """Dijkstra with ordered road-name stages; no stop/road reordering."""
    first = (start, 0)
    queue, best, prev = [(0, first)], {first: 0}, {}
    while queue:
        cost, state = heapq.heappop(queue)
        if cost != best[state]:
            continue
        node, stage = state
        if node == end and stage == len(allowed)-1:
            seq = []
            while state != first:
                old, edge = prev[state]
                if edge:
                    seq.append(edge)
                state = old
            seq.reverse()
            return seq
        options = [((n, stage), (node, n, dist, name, way), dist) for n, dist, name, way in edges[node] if name == allowed[stage]]
        if stage+1 < len(allowed) and node in roads[allowed[stage+1]]:
            options.append(((node, stage+1), None, 0))
        for nxt, edge, extra in options:
            total = cost+extra
            if total < best.get(nxt, float('inf')):
                best[nxt], prev[nxt] = total, (state, edge)
                heapq.heappush(queue, (total, nxt))
    raise ValueError(f'No ordered-road path: {start} -> {end}, {allowed}')

def coords(seq):
    return [xy(seq[0][0])] + [xy(e[1]) for e in seq]

def distance(seq):
    return sum(e[2] for e in seq)

def at_distance(seq, value):
    for a, b, length, *_ in seq:
        if value <= length:
            r = value/length
            return [xy(a)[i] + (xy(b)[i]-xy(a)[i])*r for i in (0,1)]
        value -= length
    return xy(seq[-1][1])

E, G, I = (scenario["roads"][key] for key in ['E', 'G', 'I'])
J, A, V = (scenario["roads"][key] for key in ['J', 'A', 'V'])
O, S, T, F = (scenario["roads"][key] for key in ['O', 'S', 'T', 'F'])
first_two = sorted(intersection(E, G), key=lambda n: nodes[n]['lon'])
assert len(first_two) == 2, 'Expected two distinct road junctions'
s1, s2 = first_two
s3, s4, s5 = intersection(J,A)[0], intersection(A,I)[0], intersection(I,V)[0]
old_junction = intersection(O,S)[0]
tf_junction = intersection(S,T)[0]
gf_junction = intersection(T,F)[0]
halton_junction = intersection(scenario["halton_road"],O)[0]
old_full = path(halton_junction,old_junction,[O])
old_total = distance(old_full)
# PDF Stop 6 is 206.65 m before Old Second Line. This is an inferred curb
# point, separately checked against Nominatim's building location.
stop6 = at_distance(old_full, old_total-206.65)
address = json.loads((DATA/'address.json').read_text())[0]
building = [float(address['lon']),float(address['lat'])]
school = json.loads((DATA/'school.json').read_text())[0]
school_center = [float(school['lon']),float(school['lat'])]
entrances = []
for w in ways:
    if w.get('tags',{}).get('highway') == 'service':
        for n in roads[F].intersection(w['nodes']):
            try:
                seq = path(gf_junction,n,[F])
                if distance(seq)<300 and nodes[n]['lat'] < nodes[gf_junction]['lat']:
                    entrances.append((abs(distance(seq)-90.78),n,seq,w))
            except ValueError:
                pass
_, entrance, entrance_seq, entrance_way = min(entrances, key=lambda x:x[0])
# Follow the service way from the inferred entrance; do not substitute school centroid.
wn = entrance_way['nodes']
idx = wn.index(entrance)
wn = wn[idx:] if idx < len(wn)-1 else list(reversed(wn))
service_seq = [(a,b,meters(xy(a),xy(b)),'School access candidate',entrance_way['id']) for a,b in zip(wn,wn[1:])]
stop7 = at_distance(service_seq,46.78)

stops = []
labels = scenario["labels"]
times = scenario["times"]
points = [xy(s1),xy(s2),xy(s3),xy(s4),xy(s5),stop6,stop7]
for i,(label,time,p) in enumerate(zip(labels,times,points),1):
    stops.append(dict(order=i,label=label,time=time,longitude=p[0],latitude=p[1],status='intersection_candidate' if i<=5 else 'distance_inferred',source_pages=[4,6] if i<=3 else [6],approved=False))

specs = [
    (s1,s2,[E],178.58),
    (s2,s3,[E,I,scenario["silicon_road"],J],73.09+67.79+140.81+201.4),
    (s3,s4,[A],142.63),
    (s4,s5,[I],229.1),
    (s5,old_junction,[I,scenario["march_road"],scenario["halton_road"],O],388.72+577.42+124.45+1160),
    (old_junction,gf_junction,[S,T],1530+339.84),
]
route_paths = [path(a,b,rd) for a,b,rd,_ in specs]
# Split Old Carp geometry at the distance-derived Stop 6 rather than drawing a straight connector.
def split_line(line, from_start):
    left=[line[0]]
    for k,(a,b) in enumerate(zip(line,line[1:])):
        length=meters(a,b)
        if from_start<=length:
            r=from_start/length
            p=[a[j]+(b[j]-a[j])*r for j in (0,1)]
            return left+[p],[p]+line[k+1:]
        left.append(b)
        from_start-=length
    raise ValueError('Split past end')
line5,line6start=split_line(coords(route_paths[4]),distance(route_paths[4])-206.65)
lines=[coords(p) for p in route_paths[:4]]+[line5,line6start+coords(route_paths[5])[1:]+coords(entrance_seq)[1:]]
access_left,_=split_line(coords(service_seq),46.78)
lines[-1]+=access_left[1:]
expected=[178.58,483.09,142.63,229.1,2250.59,2214.05]
legs=[]
road_sequences=[[E],[E,I,scenario["silicon_road"],J],[A],[I],[I,scenario["march_road"],scenario["halton_road"],O],[O,S,T,F,'School access candidate']]
for i,line in enumerate(lines):
    actual=sum(meters(a,b) for a,b in zip(line,line[1:]))
    p,q=stops[i],stops[i+1]
    url='https://www.google.com/maps/dir/?'+urlencode(dict(api=1,origin=f'{p["latitude"]},{p["longitude"]}',destination=f'{q["latitude"]},{q["longitude"]}',travelmode='driving'))
    legs.append(dict(from_stop=i+1,to_stop=i+2,pdf_m=expected[i],osm_m=round(actual,2),difference_m=round(actual-expected[i],2),coordinates=line,road_sequence=road_sequences[i],maps_url=url,status='review_required'))
pdf_sum=sum(expected)
osm_sum=sum(x['osm_m'] for x in legs)
result=dict(route=scenario['route'],run=scenario['run'],source_pdf=scenario['source_pdf'],source_pages=[4,5,6],pdf_summary_km=5.5,pdf_segment_total_m=round(pdf_sum,2),osm_candidate_total_m=round(osm_sum,2),osm_timestamp=raw['osm3s']['timestamp_osm_base'],routing_status='candidate_not_approved',stops=stops,legs=legs,stop6_building_distance_m=round(meters(stop6,building),2),school_center=school_center,school_entrance_way=entrance_way['id'],school_entrance_tags=entrance_way['tags'],school_entrance_road_distance_m=round(distance(entrance_seq),2),notes=['Stop coordinates are map candidates, not surveyed bus stopping positions.','Stop 6 position inferred 206.65m before Old Second Line; building coordinate is a separate cross-check.','School access inferred from PDF distance and OSM service geometry; bus entrance needs confirmation.','No live traffic, vehicle dimensions, turn restrictions or bus operating permissions validated.','Google Maps links may recalculate a different road sequence; offline geometry is the constrained candidate.'])
(OUT/'route.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
features=[dict(type='Feature',properties={k:v for k,v in s.items() if k not in {'longitude','latitude'}},geometry=dict(type='Point',coordinates=[s['longitude'],s['latitude']])) for s in stops]
features += [dict(type='Feature',properties={k:v for k,v in leg.items() if k not in {'coordinates','maps_url'}},geometry=dict(type='LineString',coordinates=leg['coordinates'])) for leg in legs]
(OUT/'route.geojson').write_text(json.dumps(dict(type='FeatureCollection',features=features),ensure_ascii=False,indent=2))
with (OUT/'stops.csv').open('w') as f:
    w=csv.DictWriter(f,fieldnames=list(stops[0]));w.writeheader();w.writerows(stops)
template=(ROOT/'viewer.html').read_text()
(OUT/'index.html').write_text(template.replace('/*ROUTE_DATA*/',json.dumps(result,ensure_ascii=False)).replace('/*MAP_CONTEXT*/',json.dumps([dict(name=w.get('tags',{}).get('name',''),coordinates=[xy(n) for n in w['nodes']]) for w in ways if w.get('tags',{}).get('highway') not in {'footway','path','cycleway','construction','proposed'}],ensure_ascii=False)))
print(json.dumps({k:v for k,v in result.items() if k not in {'stops','legs'}},ensure_ascii=False,indent=2))
print('Leg checks:',[(l['from_stop'],l['to_stop'],l['pdf_m'],l['osm_m']) for l in legs])
