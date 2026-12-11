"""The standalone GPX export script (tools/gpx-export): synthetic data only."""
from datetime import date, datetime, timezone
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import unittest
import xml.etree.ElementTree as ET

import test_review_regressions as rr
from test_review_regressions import A, B, at_distance, move, stop

SCRIPT = Path(__file__).resolve().parents[1] / 'tools' / 'gpx-export' / 'export_run.py'
spec = importlib.util.spec_from_file_location('gpx_export', SCRIPT)
gpx = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gpx)
NS = {'g': 'http://www.topografix.com/GPX/1/1'}
NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)


def line(n, start=0.0):
    """n stops along a synthetic road, one leg between each, as read_version returns them."""
    pts = [[-75.7 + (start + i) * 0.001, 45.4] for i in range(n)]
    stops = [dict(seq=i + 1, name=f'EXAMPLE AT SAMPLE {i + 1}', point_id=f'p{i + 1}', location_state='HAS_CANDIDATES',
                  selected_lon=None, selected_lat=None, auto_lon=p[0], auto_lat=p[1]) for i, p in enumerate(pts)]
    legs = [dict(seq=i + 1, from_point_id=f'p{i + 1}', to_point_id=f'p{i + 2}',
                 geometry_json=json.dumps([pts[i], [pts[i][0] + .0005, 45.4005], pts[i + 1]])) for i in range(n - 1)]
    return dict(id='v', version_no=2, content_state='FROZEN', lifecycle_state='ACTIVE', approved_at='x',
                effective_from=None, full_run='ISA.001', main_route='V35', stops=stops, legs=legs)


def parse(data, **kw):
    return ET.fromstring(gpx.build_gpx(data, now=NOW, **kw))


class GpxShapeTest(unittest.TestCase):
    def test_only_standard_metadata_waypoints_and_one_track(self):
        root = parse(line(3))
        self.assertEqual([c.tag.split('}')[1] for c in root], ['metadata', 'wpt', 'wpt', 'wpt', 'trk'])
        self.assertEqual(root.findall('.//g:rte', NS) + root.findall('.//g:extensions', NS), [])
        self.assertNotIn('xmlns:sn', gpx.build_gpx(line(3), now=NOW).decode())
        self.assertEqual([w.find('g:name', NS).text for w in root.findall('g:wpt', NS)],
                         ['01 EXAMPLE AT SAMPLE 1', '02 EXAMPLE AT SAMPLE 2', '03 EXAMPLE AT SAMPLE 3'])
        [seg] = root.findall('g:trk/g:trkseg', NS)
        points = [(p.get('lon'), p.get('lat')) for p in seg]
        self.assertEqual(len(points), 5)                       # 3 per leg, the shared stop once
        self.assertTrue(all(len(v.split('.')[1]) == 7 for p in points for v in p))
        self.assertEqual(root.find('g:metadata/g:time', NS).text, '2026-12-10T12:00:00Z')

    def test_stop_numbers_widen_past_99(self):
        names = [w.find('g:name', NS).text for w in parse(line(105)).findall('g:wpt', NS)]
        self.assertEqual((names[0][:4], names[-1][:4]), ('001 ', '105 '))
        self.assertEqual(names, sorted(names))

    def test_rider_count_is_removed_and_location_words_kept(self):
        data = line(2)
        data['stops'][0]['name'] = '1030 OLD CARP RD NW (11) (C)'
        data['stops'][1]['name'] = 'HWY 7 AT A & B <SE> (3)'
        raw = gpx.build_gpx(data, now=NOW).decode()
        names = [w.find('g:name', NS).text for w in ET.fromstring(raw).findall('g:wpt', NS)]
        self.assertEqual(names, ['01 1030 OLD CARP RD NW', '02 HWY 7 AT A & B <SE>'])
        self.assertNotIn('(11)', raw)
        self.assertIn('&amp; B &lt;SE&gt;', raw)               # escaped, still well-formed

    def test_a_stop_without_a_usable_name_is_refused(self):
        data = line(2)
        data['stops'][1]['name'] = '(11)'
        with self.assertRaisesRegex(gpx.Refused, 'stop_name_missing: stop 2'):
            gpx.build_gpx(data)

    def test_loops_and_revisits_keep_their_order(self):
        data = line(2)
        a, b = data['stops'][0], data['stops'][1]
        p, q = [a['auto_lon'], a['auto_lat']], [b['auto_lon'], b['auto_lat']]
        data['legs'][0]['geometry_json'] = json.dumps([p, q, q, p, q])  # out, back, out again
        seg = parse(data).find('g:trk/g:trkseg', NS)
        self.assertEqual(len(seg), 4)                           # only the adjacent repeat merged

    def test_missing_duplicate_broken_and_degenerate_legs_are_refused(self):
        data = line(4); del data['legs'][1]
        with self.assertRaisesRegex(gpx.Refused, 'missing_leg: stop 2 -> 3'):
            gpx.build_gpx(data)
        data = line(3); data['legs'].append(dict(data['legs'][0]))
        with self.assertRaisesRegex(gpx.Refused, 'duplicate_leg_rows'):
            gpx.build_gpx(data)
        data = line(3); g = json.loads(data['legs'][1]['geometry_json']); g[0][1] += .00001   # about 1 m off
        data['legs'][1]['geometry_json'] = json.dumps(g)
        with self.assertRaisesRegex(gpx.Refused, 'disconnected_legs: at stop 2'):
            gpx.build_gpx(data)
        data = line(2); p = [data['stops'][0]['auto_lon'], 45.4]
        data['legs'][0]['geometry_json'] = json.dumps([p, p])
        with self.assertRaisesRegex(gpx.Refused, 'missing_leg_geometry: stop 1 -> 2'):
            gpx.build_gpx(data)
        data = line(2); data['legs'][0]['geometry_json'] = json.dumps([[float('nan'), 45.4], [-75.7, 45.4]])
        with self.assertRaisesRegex(gpx.Refused, 'invalid_coordinate'):
            gpx.build_gpx(data)

    def test_invalid_schema_boundary_and_geometry_payloads_are_refused(self):
        for raw in ([[180, 45.4], [-75.7, 45.4]],
                    [[179.999999999, 45.4], [179.99, 45.4]],
                    [[-75.7, 45.4], [-75.700000001, 45.4]]):
            data = line(2)
            data['legs'][0]['geometry_json'] = json.dumps(raw)
            with self.assertRaises(gpx.Refused):
                gpx.build_gpx(data)
        for raw in ('{broken', '{"bad": "shape"}'):
            data = line(2)
            data['legs'][0]['geometry_json'] = raw
            with self.assertRaisesRegex(gpx.Refused, 'invalid_leg_geometry: stop 1 -> 2'):
                gpx.build_gpx(data)

    def test_rounding_differences_between_legs_are_joined(self):
        data = line(3); g = json.loads(data['legs'][1]['geometry_json']); g[0][0] += 1e-9
        data['legs'][1]['geometry_json'] = json.dumps(g)
        self.assertEqual(len(parse(data).find('g:trk/g:trkseg', NS)), 5)

    def test_future_and_unactivated_versions_say_so(self):
        data = line(2); data.update(lifecycle_state='PENDING_EFFECTIVE', effective_from='2027-01-05')
        root = parse(data, today=date(2026, 12, 10))
        self.assertIn('NOT YET EFFECTIVE', root.find('g:metadata/g:name', NS).text)
        self.assertIn('2027-01-05', root.find('g:trk/g:name', NS).text)
        self.assertEqual(gpx.file_name(data, today=date(2026, 12, 10)), 'V35-ISA.001-v2-not-effective-2027-01-05-full.gpx')
        self.assertIn('NOT ACTIVATED', parse(data, today=date(2027, 1, 6)).find('g:metadata/g:desc', NS).text)
        self.assertEqual(gpx.file_name(line(2)), 'V35-ISA.001-v2-full.gpx')


class GpxFromDatabaseTest(rr.ExceptionOnlyApprovalTest):
    def test_export_of_an_approved_version_and_refusal_of_a_draft(self):
        from backend.approval import approve
        from prototype.road_geometry import meters
        self.save_located([stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', meters(A, B) + 12), stop(2, 3, '')],
                          [A, B], [at_distance(A, 20, 0), at_distance(B, 30, 180)])
        self.drain()
        run = lambda: subprocess.run([sys.executable, str(SCRIPT), '--database', str(self.path),
                                      '--version-id', self.version], capture_output=True)
        draft = run()
        self.assertEqual(draft.returncode, 1)
        self.assertIn('approved_version_required', draft.stderr.decode())
        approve(self.engine, 'tester', self.version, self.revision(), 'go', {})
        done = run()
        self.assertEqual(done.returncode, 0, done.stderr.decode())
        root = ET.fromstring(done.stdout)
        self.assertEqual([w.find('g:name', NS).text for w in root.findall('g:wpt', NS)], ['01 STOP 1', '02 STOP 2'])
        self.assertGreaterEqual(len(root.find('g:trk/g:trkseg', NS)), 2)
        self.assertIn('suggested file name: V99-SYN.902-v1-full.gpx', done.stderr.decode())


for name in [n for n in dir(rr.ExceptionOnlyApprovalTest) if n.startswith('test_')]:
    setattr(GpxFromDatabaseTest, name, None)   # run only this class's own test here

if __name__ == '__main__':
    unittest.main()
