"""Meaningful geometry/contract checks for the reconstructed sample."""
import json
from pathlib import Path
from build import meters

from build import OUT
p = OUT
r = json.loads((p/'route.json').read_text())
assert len(r['stops']) == 7 and len(r['legs']) == 6
assert r['stops'][0]['longitude'] != r['stops'][1]['longitude']
assert abs(r['pdf_segment_total_m']-5498.04)<0.01
for i,leg in enumerate(r['legs']):
    a,b = r['stops'][i:i+2]
    assert meters(leg['coordinates'][0],[a['longitude'],a['latitude']])<.05
    assert meters(leg['coordinates'][-1],[b['longitude'],b['latitude']])<.05
    # No off-road jumps hidden in concatenated multi-road geometry.
    assert max(meters(x,y) for x,y in zip(leg['coordinates'],leg['coordinates'][1:]))<300
    assert abs(sum(meters(x,y) for x,y in zip(leg['coordinates'],leg['coordinates'][1:]))-leg['osm_m'])<.02
assert r['routing_status']=='candidate_not_approved'
assert all(not s['approved'] for s in r['stops'])
assert r['school_entrance_tags']['service']=='parking_aisle'
assert len(json.loads((p/'route.geojson').read_text())['features'])==13
assert '/*ROUTE_DATA*/' not in (p/'index.html').read_text()
print('PASS: distinct stops, ordered endpoints, continuous geometry, distance totals, GeoJSON, unapproved school access state.')
