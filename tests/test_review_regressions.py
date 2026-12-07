"""Regressions from review of persistence PR 4: arrival heading, school access, recorded dates, pending dependants."""
import json
import math
import os
import tempfile
import unittest
from pathlib import Path

from sqlalchemy import select

from backend.approval import approve
from backend.db import new_id, utcnow, write_tx
from backend.db.schema import conflicts, point_candidates, version_dates, version_points, version_segments
from backend.map_builder import RoadMap
from backend.recheck import run_once
from backend.review import accept_conflict, decide_point
from backend.store import save_run, update_vehicle, version_view
from storage_helpers import StorageCase, make_cipher

ORIGIN = (-75.7, 45.4)
COS = math.cos(math.radians(45.4))


def offset(point, metres, bearing):
    """A point `metres` from `point` on a compass bearing (small distances)."""
    rad = math.radians(bearing)
    return [point[0] + metres * math.sin(rad) / 111320 / COS, point[1] + metres * math.cos(rad) / 111320]


A = list(ORIGIN)
B = offset(A, 100, 45)
C = offset(A, 200, 45)
GATE = offset(B, 25, 315)
SCHOOL = offset(B, 50, 315)


def move(seq, action, road, direction, metres, raw=None):
    return dict(kind='move', step_seq=seq, action=action, road=road, dir=direction, dist=raw or f'{metres} m',
                dist_m=metres, time='7:00 AM')


def stop(seq, step_seq, name):
    return dict(kind='stop', seq=seq, step_seq=step_seq, time='7:00 AM')


class RegressionCase(StorageCase):
    def setUp(self):
        self.make_db()
        self.cipher = make_cipher()
        self.maps = tempfile.TemporaryDirectory()
        self.addCleanup(self.maps.cleanup)
        nodes = [dict(type='node', id=i, lon=p[0], lat=p[1]) for i, p in
                 ((1, A), (2, B), (3, C), (30, GATE), (31, SCHOOL))]
        nodes.append(dict(type='node', id=99, lon=SCHOOL[0] + .0002, lat=SCHOOL[1] + .0001,
                          tags=dict(amenity='school', name='Demo School')))
        ways = [dict(type='way', id=10, nodes=[1, 2, 3], tags=dict(name='Example Road', highway='residential')),
                dict(type='way', id=20, nodes=[2, 30, 31], tags=dict(highway='service'))]
        Path(self.maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        os.environ['MAP_DATA_DIR'] = self.maps.name
        self.addCleanup(os.environ.pop, 'MAP_DATA_DIR', None)

    def tearDown(self):
        self.drop_db()

    def roads(self):
        return RoadMap(self.maps.name)

    def drain(self, factory=None):
        while run_once(self.engine, factory or self.roads):
            pass

    def save(self, names, steps, key='job'):
        stops = [dict(seq=i + 1, name=n, raw=n, time='7:00 AM', students=[]) for i, n in enumerate(names)]
        run = dict(run='SYN.900', description='AM SYNTHETIC', steps=steps, stops=stops, checks=dict(ok=True))
        job = dict(owner='tester', sha256='0' * 64, size=1, result=dict(
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            header=dict(route='V99'), runs=[run], generated=[], schema_version='test'))
        receipt = save_run(self.engine, self.cipher, 'tester', key, 0, key, dict(body_group='BIG_YELLOW'), job)
        self.version = receipt['version_id']
        self.points = [s['point_id'] for s in self.view()['run']['stops']]

    def view(self):
        return version_view(self.engine, 'tester', self.version)

    def revision(self):
        return self.view()['version']['draft_revision']

    def pin(self, index, position, key, action='CONFIRM'):
        return decide_point(self.engine, 'tester', self.version, self.points[index], self.revision(), key, dict(
            action=action, manual_position=dict(longitude=position[0], latitude=position[1]),
            basis=dict(text='Synthetic regression position')))

    def segments(self):
        with self.engine.connect() as conn:
            return conn.execute(select(version_segments).where(version_segments.c.version_id == self.version)
                                .order_by(version_segments.c.step_from)).all()

    def open(self, kind=None):
        with self.engine.connect() as conn:
            rows = conn.execute(select(conflicts).where(conflicts.c.version_id == self.version,
                                                        conflicts.c.state == 'OPEN')).all()
        return [c for c in rows if kind is None or c.kind == kind]


class ArrivalHeadingTest(RegressionCase, unittest.TestCase):
    def test_turning_back_on_the_same_road_after_a_stop_is_not_passed(self):
        # Stop 2 is reached heading NE; the route book then goes back SW on the same road.
        self.save(['FIRST', 'SECOND', 'THIRD'], [
            stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, ''),
            move(4, 'Continue', 'EXAMPLE RD', 'SW', 100), stop(3, 5, '')])
        for i, p in enumerate((A, B, A)):
            self.pin(i, p, f'p{i}')
        self.drain()
        first, second = self.segments()
        self.assertEqual(first.check_state, 'PASSED')
        self.assertEqual(second.check_state, 'CONFLICT')
        self.assertEqual([c.kind for c in self.open() if c.object_id == second.id], ['DISCONNECTED'])
        # A route error is never settled by a basis the way a distance difference is.
        from backend.store import StoreError
        [route_error] = self.open('DISCONNECTED')
        with self.assertRaises(StoreError):
            accept_conflict(self.engine, 'tester', self.version, route_error.id, self.revision(), 'r',
                            dict(text='distance looked close'))


class SchoolAccessTest(RegressionCase, unittest.TestCase):
    def test_school_access_road_known_to_the_preview_is_known_to_the_recheck(self):
        self.save(['FIRST', 'DEMO SCHOOL ACC'], [
            stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100),
            move(3, 'Turn Left', 'DEMO SCHOOL ACC', 'NW', 50), stop(2, 4, '')])
        self.pin(0, A, 'a')
        self.pin(1, SCHOOL, 'b')
        self.drain()
        [segment] = self.segments()
        self.assertEqual(self.open('MISSING_ROAD'), [])
        self.assertEqual(segment.check_state, 'PASSED', [json.loads(c.detail_json) for c in self.open()])
        self.assertEqual(json.loads(segment.edges_json)['road_sequence'][0], 'EXAMPLE ROAD')


class PerRoadDistanceTest(RegressionCase, unittest.TestCase):
    """The preview flags per-road differences on a school approach; the recheck must not pass them on the total."""

    def setUp(self):
        super().setUp()
        # Route book: 135 m on the public road (map: 100 m) and 50 m on the access road (map: 50 m).
        # Total 185 m against 150 m stays inside max(50 m, 10%), so only the per-road check catches it.
        self.save(['FIRST', 'DEMO SCHOOL ACC'], [
            stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 135),
            move(3, 'Turn Left', 'DEMO SCHOOL ACC', 'NW', 50), stop(2, 4, '')])
        self.pin(0, A, 'a')
        self.pin(1, SCHOOL, 'b')
        self.drain()

    def test_per_road_difference_is_a_blocking_distance_conflict(self):
        [segment] = self.segments()
        self.assertEqual(segment.check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        [road] = issue['roads']
        self.assertEqual((road['road'], road['distance_raw'], road['tolerance_m']), ('EXAMPLE RD', ['135 m'], .5))
        self.assertTrue(issue['tolerance']['provisional'])
        self.assertEqual([(r['road'], r['expected_m'], round(r['matched_m'])) for r in issue['roads']],
                         [('EXAMPLE RD', 135, 100)])
        self.assertFalse(issue['tolerance']['source_judged'])  # book vs map is not decided by the system
        with self.engine.connect() as conn:  # the confirmed school position stays where it was put
            school = conn.execute(select(version_points).where(version_points.c.id == self.points[1])).one()
        self.assertEqual([school.selected_lon, school.selected_lat], SCHOOL)
        per_road = json.loads(segment.edges_json)['per_road']
        self.assertEqual([r['road'] for r in per_road], ['EXAMPLE RD', 'DEMO SCHOOL ACC'])

    def accept(self, rows):
        for c in rows:
            accept_conflict(self.engine, 'tester', self.version, c.id, self.revision(), 'x' + c.id,
                            dict(text='Checked on site: route-book distance includes the loop'))

    def test_approval_waits_until_the_difference_is_accepted_with_a_basis(self):
        from backend.store import StoreError
        self.accept([c for c in self.open() if c.kind != 'DISTANCE_MISMATCH'])
        with self.assertRaises(StoreError) as refused:
            approve(self.engine, 'tester', self.version, self.revision(), 'k1', {})
        items = {i['code']: i['ok'] for i in refused.exception.extra['items']}
        self.assertFalse(items['no_blocking_issues'])
        for c in self.open():
            accept_conflict(self.engine, 'tester', self.version, c.id, self.revision(), 'x' + c.id,
                            dict(text='Checked on site: route-book distance includes the loop'))
        receipt = approve(self.engine, 'tester', self.version, self.revision(), 'k2', {})
        self.assertIn(receipt['lifecycle_state'], ('ACTIVE', 'PENDING_EFFECTIVE'))


class RepeatedRoadTest(RegressionCase, unittest.TestCase):
    """A road driven twice is measured per occurrence; a total that happens to agree never passes it."""

    def setUp(self):
        super().setUp()
        p1 = offset(A, 100, 90)
        q1 = offset(p1, 100, 0)
        q2 = offset(q1, 100, 90)
        p3 = offset(p1, 100, 90)
        self.end = offset(p3, 100, 90)
        nodes = [dict(type='node', id=i, lon=p[0], lat=p[1]) for i, p in
                 ((1, A), (2, p1), (3, q1), (4, q2), (5, p3), (6, self.end))]
        ways = [dict(type='way', id=10, nodes=[1, 2], tags=dict(name='Main Street', highway='residential')),
                dict(type='way', id=11, nodes=[2, 3, 4, 5], tags=dict(name='Loop Road', highway='residential')),
                dict(type='way', id=12, nodes=[5, 6], tags=dict(name='Main Street', highway='residential'))]
        Path(self.maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        # Route book 150 + 200 + 150 m; the map has 100 + 300 + 100 m. Totals agree at 500 m.
        self.save(['FIRST', 'SECOND'], [
            stop(1, 1, ''), move(2, 'Continue', 'MAIN ST', 'E', 150), move(3, 'Turn Left', 'LOOP RD', 'N', 200),
            move(4, 'Turn Left', 'MAIN ST', 'E', 150), stop(2, 5, '')])
        self.pin(0, A, 'a')
        self.pin(1, self.end, 'b')

    def test_each_occurrence_is_checked_in_route_order(self):
        self.drain()
        [segment] = self.segments()
        self.assertEqual(segment.check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        self.assertEqual([(r['road'], r['expected_m'], round(r['matched_m'])) for r in issue['roads']],
                         [('MAIN ST', 150, 100), ('LOOP RD', 200, 300), ('MAIN ST', 150, 100)])

    def test_occurrences_that_cannot_be_split_are_incomplete_not_passed(self):
        from unittest import mock
        with mock.patch.object(RoadMap, 'per_road_distances', staticmethod(lambda groups, edges: (None, None))):
            self.drain()
        [segment] = self.segments()
        self.assertEqual(segment.check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        self.assertTrue(issue['incomplete'])

    def test_unsplittable_path_returns_nothing(self):
        groups = [dict(road='A', moves=[dict(dist_m=1)]), dict(road='B', moves=[dict(dist_m=1)]),
                  dict(road='A', moves=[dict(dist_m=1)])]
        edges = [(1, 2, 5.0, 'A', None)]  # the B stage had no edge of its own
        self.assertEqual(RoadMap.per_road_distances(groups, edges), (None, None))


class SourcePrecisionTest(RegressionCase, unittest.TestCase):
    """Tolerance is the precision the route book prints, not a fixed margin and not the 30 m position rule."""

    def test_tolerance_follows_printed_precision(self):
        from backend.recheck import source_tolerance_m
        self.assertEqual([source_tolerance_m(r) for r in ('0.1 km', '0.10 km', '1.25 km', '100 m', '120 m', '123 m')],
                         [50, 5, 5, 50, 5, .5])
        self.assertAlmostEqual(source_tolerance_m('904.36 m'), .005)  # kept, not rounded to 0.0

    def run_with(self, raw):
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100, raw),
                                        stop(2, 3, '')])
        self.pin(0, A, 'a')
        self.pin(1, offset(A, 140, 45), 'b')  # 140 m along the road
        self.drain()
        return self.segments()[0]

    def test_centimetre_tolerance_is_reported_unrounded(self):
        self.run_with('100.00 m')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        self.assertAlmostEqual(issue['roads'][0]['tolerance_m'], .005)

    def test_difference_inside_rounding_does_not_block(self):
        segment = self.run_with('0.1 km')  # 40 m off, printed to ±50 m
        self.assertEqual(segment.check_state, 'PASSED')
        self.assertEqual(self.open('DISTANCE_MISMATCH'), [])
        # Still recorded with both distances and the provisional tolerance, graded "within tolerance".
        [shown] = self.view()['run']['map']['segments']
        self.assertEqual(shown['distance_state'], 'WITHIN_TOLERANCE')
        [row] = shown['per_road']
        self.assertEqual((row['expected_m'], row['tolerance_m'], row['tolerance_provisional'], row['status']),
                         (100, 50, True, 'WITHIN_TOLERANCE'))
        self.assertAlmostEqual(row['deviation_m'], 40, delta=1)

    def test_undeterminable_tolerance_is_never_passed(self):
        self.assertEqual(self.run_with('about 100 m').check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        self.assertEqual([(r['status'], r['tolerance_m']) for r in issue['roads']], [('UNDETERMINED', None)])

    def test_missing_route_book_distance_is_never_passed(self):
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), dict(move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), dist_m=None),
                                        stop(2, 3, '')])
        self.pin(0, A, 'a')
        self.pin(1, B, 'b')
        self.drain()
        self.assertEqual(self.segments()[0].check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        self.assertEqual((issue['incomplete'], issue['reason']), (True, 'route_book_distance_missing'))

    def test_difference_beyond_printed_precision_is_reported_per_road(self):
        self.assertEqual(self.run_with('0.10 km').check_state, 'CONFLICT')  # same 40 m, printed to ±5 m
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        [road] = issue['roads']
        self.assertEqual((road['road'], road['distance_raw'], road['expected_m'], road['tolerance_m']),
                         ('EXAMPLE RD', ['0.10 km'], 100, 5))
        self.assertAlmostEqual(road['matched_m'], 140, delta=1)


class StructuredImportTest(RegressionCase, unittest.TestCase):
    """Server verification path: structured Run data in, recheck on the database Run, no PDF anywhere."""

    def test_imported_run_rechecks_like_a_saved_one(self):
        from backend.db.schema import parse_results, source_files
        from backend.manage import import_runs
        steps = [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 135),
                 move(3, 'Turn Left', 'DEMO SCHOOL ACC', 'NW', 50), stop(2, 4, '')]
        stops = [dict(seq=i + 1, name=n, raw=n, time='7:00 AM', students=[]) for i, n in
                 enumerate(['FIRST', 'DEMO SCHOOL ACC'])]
        result = dict(upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
                      upload_preferences=dict(vehicle_body_group='BIG_YELLOW'), header=dict(route='V99'),
                      schema_version='test', generated=[],
                      runs=[dict(run='SYN.901', description='AM', steps=steps, stops=stops, checks=dict(ok=True))])
        path = Path(self.maps.name, 'structured.json')
        path.write_text(json.dumps(result))
        [receipt] = import_runs(self.engine, str(path), ['SYN.901'], login='tester', cipher=self.cipher)
        self.assertEqual(import_runs(self.engine, str(path), ['SYN.901'], login='tester', cipher=self.cipher),
                         [receipt])  # re-running is idempotent
        self.version = receipt['version_id']
        self.points = [s['point_id'] for s in self.view()['run']['stops']]
        self.pin(0, A, 'a')
        self.pin(1, SCHOOL, 'b')
        self.drain()
        self.assertEqual([c.kind for c in self.open('DISTANCE_MISMATCH')], ['DISTANCE_MISMATCH'])
        with self.engine.connect() as conn:
            source = conn.execute(select(source_files)).one()
            stored = conn.execute(select(parse_results)).one()
        self.assertEqual(source.temp_state, 'CLEANED')
        payload = self.cipher.decrypt_json(stored.enc_payload, self.cipher.context(
            'parse_results', 'enc_payload', stored.id, stored.source_file_id))
        self.assertNotIn('runs', payload)


class RecordedDateTest(RegressionCase, unittest.TestCase):
    def ready(self):
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')])
        self.pin(0, A, 'a')
        self.pin(1, B, 'b')
        self.drain()
        for c in self.open():
            accept_conflict(self.engine, 'tester', self.version, c.id, self.revision(), 'x' + c.id,
                            dict(text='Reviewed in synthetic test'))

    def add_date(self, state, value):
        with write_tx(self.engine) as conn:
            conn.execute(version_dates.insert().values(id=new_id(), version_id=self.version,
                                                       kind='EFFECTIVE_CHANGE', raw_text=value,
                                                       normalized=value, state=state))

    def test_confirmed_future_date_in_the_version_is_not_bypassed_by_an_empty_request(self):
        self.ready()
        self.add_date('CONFIRMED', '2099-09-01')
        from backend.store import StoreError
        with self.assertRaises(StoreError) as refused:
            approve(self.engine, 'tester', self.version, self.revision(), 'k1',
                    dict(effective_from='2026-01-01'))
        self.assertEqual(refused.exception.code, 'effective_date_mismatch')
        receipt = approve(self.engine, 'tester', self.version, self.revision(), 'k2', {})
        self.assertEqual((receipt['lifecycle_state'], receipt['effective_from']), ('PENDING_EFFECTIVE', '2099-09-01'))

    def test_unconfirmed_effective_date_blocks_approval(self):
        self.ready()
        self.add_date('PARSED', '2099-09-01')
        from backend.store import StoreError
        with self.assertRaises(StoreError) as refused:
            approve(self.engine, 'tester', self.version, self.revision(), 'k', {})
        items = {i['code']: i['ok'] for i in refused.exception.extra['items']}
        self.assertFalse(items['effective_date_confirmed'])


class PendingDependantsTest(RegressionCase, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')])
        with write_tx(self.engine) as conn:  # stop 2's candidate was inferred from stop 1
            conn.execute(point_candidates.insert().values(
                id=new_id(), version_id=self.version, point_id=self.points[1], lon=B[0], lat=B[1],
                source_type='ROUTE_BOOK_DISTANCE', evidence_json=json.dumps(dict(anchor_stop=1)),
                input_revision=1, created_at=utcnow()))
        self.pin(1, C, 'b')  # confirmed 200 m out, away from where stop 1 implies
        self.drain()

    def vehicle(self, key):
        update_vehicle(self.engine, 'tester', self.version, self.revision(), key, 'MINIBUS', None, 'test')

    def test_anchor_move_then_vehicle_change_keeps_dependant_work(self):
        self.pin(0, A, 'a')
        self.vehicle('v')  # replaces the queued job before the worker runs
        self.drain()
        self.assertEqual([c.object_id for c in self.open('BASELINE_CHANGED')], [self.points[1]])

    def test_change_while_the_job_runs_keeps_dependant_work(self):
        self.pin(0, A, 'a')

        def factory():
            self.vehicle('v2')
            return self.roads()

        run_once(self.engine, factory)
        self.drain()
        self.assertEqual([c.object_id for c in self.open('BASELINE_CHANGED')], [self.points[1]])
        with self.engine.connect() as conn:
            row = conn.execute(select(version_points).where(version_points.c.id == self.points[1])).one()
        self.assertEqual([row.selected_lon, row.selected_lat], C)  # never moved


if __name__ == '__main__':
    unittest.main()
