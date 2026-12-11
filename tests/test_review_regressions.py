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
from backend.db.schema import (conflicts, point_candidates, point_decisions, processing_jobs, version_dates, version_points,
                               trip_versions, upload_runs, version_segments)
from backend.map_builder import RoadMap
from backend.recheck import run_once
from backend.review import accept_conflict, decide_point
from backend.store import StoreError, save_run, update_vehicle, version_view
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


class RecheckFindsUnlocatedTest(RegressionCase, unittest.TestCase):
    """A draft saved before a stop could be placed gets the builder's current result on recheck."""

    def candidates(self, index):
        return [c for c in self.view()['run']['stops'][index]['candidates'] if not c.get('reference_only')]

    def test_recheck_offers_a_route_book_position_for_an_unlocated_intersection(self):
        from prototype.road_geometry import meters
        # Saved with no map result (as before intersection stops were inferred): stop 2 is unlocated.
        self.save(['EXAMPLE AT FIRST', 'EXAMPLE AT MISSING LANE'], [
            stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')])
        self.assertEqual(self.candidates(1), [])
        self.pin(0, A, 'a')
        self.drain()
        [found] = self.candidates(1)
        self.assertLess(meters(found['coordinates'], B), 2)
        self.assertEqual(found['source_type'], 'ROUTE_BOOK_DISTANCE')
        self.assertEqual([c for c in self.open('UNLOCATED') if c.object_id == self.points[1]], [])
        [segment] = self.segments()
        self.assertEqual(segment.check_state, 'PASSED', [json.loads(c.detail_json) for c in self.open()])

    def test_recheck_records_why_a_stop_is_still_unlocated(self):
        self.save(['EXAMPLE AT FIRST', 'NOWHERE AT MISSING LANE'], [
            stop(1, 1, ''), move(2, 'Continue', 'NOWHERE RD', 'NE', 100), stop(2, 3, '')])
        self.pin(0, A, 'a')
        self.drain()
        self.assertEqual(self.candidates(1), [])
        [unlocated] = [c for c in self.open('UNLOCATED') if c.object_id == self.points[1]]
        detail = json.loads(unlocated.detail_json)
        self.assertEqual(detail['reason'], 'road_not_in_local_map')
        self.assertEqual(detail['inference_error'], 'route_book_road_not_in_map')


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
        # 35 m off on one road is beyond the 30 m tolerance; the access road matches.
        self.save(['FIRST', 'DEMO SCHOOL ACC'], [
            stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 135),
            move(3, 'Turn Left', 'DEMO SCHOOL ACC', 'NW', 50), stop(2, 4, '')])
        self.pin(0, A, 'a')
        self.pin(1, SCHOOL, 'b', action='SAVE_SELECTION')  # a confirmed pair only records the difference
        self.drain()

    def test_per_road_difference_is_a_blocking_distance_conflict(self):
        [segment] = self.segments()
        self.assertEqual(segment.check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        [road] = issue['roads']
        self.assertEqual((road['road'], road['distance_raw'], road['tolerance_m']), ('EXAMPLE RD', ['135 m'], 30))
        self.assertEqual([(r['road'], r['expected_m'], round(r['matched_m'])) for r in issue['roads']],
                         [('EXAMPLE RD', 135, 100)])
        with self.engine.connect() as conn:  # the confirmed school position stays where it was put
            school = conn.execute(select(version_points).where(version_points.c.id == self.points[1])).one()
        self.assertEqual([school.selected_lon, school.selected_lat], SCHOOL)
        per_road = json.loads(segment.edges_json)['per_road']
        self.assertEqual([r['road'] for r in per_road], ['EXAMPLE RD', 'DEMO SCHOOL ACC'])

    def accept(self, rows):
        for c in rows:
            accept_conflict(self.engine, 'tester', self.version, c.id, self.revision(), 'x' + c.id,
                            dict(text='Checked on site: route-book distance includes the loop'))

    def test_length_is_confirmed_in_one_click_then_approval_proceeds(self):
        from backend.store import StoreError
        with self.assertRaises(StoreError) as refused:
            approve(self.engine, 'tester', self.version, self.revision(), 'k1', {})
        items = {i['code']: i['ok'] for i in refused.exception.extra['items']}
        self.assertFalse(items['no_blocking_issues'])
        for c in [c for c in self.open() if c.blocking and c.kind == 'DISTANCE_MISMATCH']:  # no note needed to confirm a length per the route book
            accept_conflict(self.engine, 'tester', self.version, c.id, self.revision(), 'x' + c.id, {})
        self.pin(1, SCHOOL, 'confirm')
        self.drain()
        receipt = approve(self.engine, 'tester', self.version, self.revision(), 'k2', {})
        self.assertIn(receipt['lifecycle_state'], ('ACTIVE', 'PENDING_EFFECTIVE'))

    def test_editing_an_approved_route_lists_nothing_already_handled(self):
        from backend.approval import create_revision
        for c in [c for c in self.open() if c.blocking and c.kind == 'DISTANCE_MISMATCH']:
            accept_conflict(self.engine, 'tester', self.version, c.id, self.revision(), 'x' + c.id, {})
        self.pin(1, SCHOOL, 'confirm')
        self.drain()
        approve(self.engine, 'tester', self.version, self.revision(), 'k2', {})
        approved = self.version
        self.version = create_revision(self.engine, self.cipher, 'tester', approved, 'edit')['version_id']
        self.drain()
        self.assertEqual([c.kind for c in self.open() if c.blocking], [])         # nothing to handle again
        stops = self.view()['run']['stops']
        self.assertEqual({s['seq']: s['review']['state'] for s in stops}, {1: 'AUTO_NORMAL', 2: 'AUTO_NORMAL'})
        self.assertEqual(stops[1]['review']['auto']['reason'], 'unchanged_from_active')
        self.assertEqual(stops[1]['location_state'], 'HAS_CANDIDATES')           # not a new confirmation
        with self.engine.connect() as conn:
            kept = conn.execute(select(conflicts).where(conflicts.c.version_id == self.version,
                                                        conflicts.c.state == 'ACCEPTED_WITH_BASIS')).all()
        self.assertEqual([c.kind for c in kept], ['DISTANCE_MISMATCH'])           # still settled, with who and why
        # Changing one stop rechecks only what depends on it; the others stay handled.
        self.points = [s['point_id'] for s in stops]
        self.pin(1, at_distance(SCHOOL, 60, 0), 'move')
        self.drain()
        self.assertTrue(self.open())                                               # the moved stop is checked afresh


class SegmentReasonTest(RegressionCase, unittest.TestCase):
    """A segment the map cannot route says why, naming the route-book road the map lacks."""

    def test_a_road_missing_from_the_map_is_bridged_and_named(self):
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100),
                                        move(3, 'Left', 'NOWHERE LANE', 'NW', 50), stop(2, 4, '')])
        self.pin(0, A, 'a')
        self.pin(1, C, 'b')
        self.drain()
        # The map has no NOWHERE LANE: navigation bridges the leg, the road is named, and the length decides.
        [segment] = self.view()['run']['map']['segments']
        self.assertEqual(segment['bridge']['skipped'], ['EXAMPLE RD', 'NOWHERE LANE'])
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]   # 200 m against 150 m
        self.assertTrue(issue['roads'][0]['bridged'])
        self.assertEqual(self.open('MISSING_ROAD'), [])

    def test_a_step_without_a_distance_is_still_bridged_and_left_for_review(self):
        nowhere = dict(move(3, 'Left', 'NOWHERE LANE', 'NW', None), dist='')
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100),
                                        nowhere, stop(2, 4, '')])
        self.pin(0, A, 'a')
        self.pin(1, C, 'b')
        self.drain()
        # Only the length comparison is skipped: the leg is drawn, says why, and never passes on its own.
        [segment] = self.view()['run']['map']['segments']
        self.assertTrue(segment['bridge']['distance_incomplete'])
        self.assertIsNone(segment['bridge']['deviation_m'])
        self.assertEqual(segment['bridge']['skipped'], ['EXAMPLE RD', 'NOWHERE LANE'])
        self.assertGreater(len(segment['bridge']['coordinates']), 2)
        self.assertNotEqual(segment.get('distance_state'), 'NORMAL')
        self.assertEqual(self.open('MISSING_ROAD'), [])
        self.assertTrue([c for c in self.open() if c.blocking])

    def test_a_direction_that_does_not_fit_the_map_is_shown_with_what_the_map_has(self):
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'SW', 200), stop(2, 3, '')])
        self.pin(0, A, 'a')
        self.pin(1, C, 'b')
        self.drain()
        [issue] = [json.loads(c.detail_json) for c in self.open('DISCONNECTED')]
        self.assertEqual(issue['reason'], 'ordered_path_not_found')
        diagnosis = issue['diagnosis']
        self.assertTrue(diagnosis['free_path'])                    # the road connects; the rule does not fit
        [m] = diagnosis['mismatches']
        self.assertEqual((m['problem'], m['road'], m['dir'], m['step_seq']), ('direction', 'EXAMPLE RD', 'SW', 2))
        self.assertLess(abs(m['map_heading'] - 45), 2)              # the map leaves NE from the first stop
        from backend.review import request_recheck
        request_recheck(self.engine, 'tester', self.version, self.revision(), 'again')
        self.drain()                                                # an open item is checked again, not doubled
        self.assertEqual(len(self.open('DISCONNECTED')), 1)

    def test_a_one_way_road_is_named_as_the_break(self):
        maps = tempfile.TemporaryDirectory()
        self.addCleanup(maps.cleanup)
        nodes = [dict(type='node', id=i, lon=p[0], lat=p[1]) for i, p in ((1, A), (2, B), (3, C))]
        ways = [dict(type='way', id=10, nodes=[1, 2, 3], tags=dict(name='Example Road', highway='residential',
                                                                    oneway='yes'))]
        Path(maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        out = RoadMap(maps.name).explain_leg(3, 1, ['EXAMPLE ROAD'], [move(2, 'Continue', 'EXAMPLE RD', 'SW', 200)])
        self.assertEqual((out['free_path'], out['stuck_after'], out['stuck_before'], out['one_way']),
                         (False, 'EXAMPLE RD', None, True))

    def test_dir_describes_the_road_entered_not_a_short_curve_at_the_junction(self):
        # March Rd runs SW into a junction; Donald B. Munro starts with a 12 m bend to the NW, then runs SW.
        j = offset(A, 300, 225)
        k = offset(j, 12, 315)
        far = offset(k, 300, 225)
        maps = tempfile.TemporaryDirectory()
        self.addCleanup(maps.cleanup)
        nodes = [dict(type='node', id=i, lon=p[0], lat=p[1]) for i, p in ((1, A), (2, j), (3, k), (4, far))]
        ways = [dict(type='way', id=10, nodes=[1, 2], tags=dict(name='March Road', highway='primary')),
                dict(type='way', id=11, nodes=[2, 3, 4], tags=dict(name='Donald B. Munro Drive', highway='primary'))]
        Path(maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        roads = RoadMap(maps.name)
        allowed = [roads.road('MARCH RD'), roads.road('DONALD B. MUNRO DR')]
        fits = [move(7, 'Right', 'MARCH RD', 'SW', 300), move(8, 'Straight', 'DONALD B. MUNRO DR', 'SW', 312)]
        line, length = roads.path(1, 4, allowed, moves=fits)
        self.assertLess(abs(length - 612), 2)                        # routed: DIR judged along the road
        self.assertEqual(roads.leg_mismatches(roads.path(1, 4, allowed, moves=fits, include_edges=True)[2], fits), [])
        wrong = [fits[0], move(8, 'Straight', 'DONALD B. MUNRO DR', 'NE', 312)]
        # The only way into the road: followed, and the differing DIR is reported rather than hidden.
        [m] = roads.leg_mismatches(roads.path(1, 4, allowed, moves=wrong, include_edges=True)[2], wrong)
        self.assertEqual((m['step_seq'], m['dir'], m['problem']), (8, 'NE', 'direction'))

    def junction_map(self, crossing):
        # March Rd runs NE -> SW through J; Donald B. Munro leaves J to the NW only (or both ways when crossing).
        j = list(A)
        ne, sw, nw, se = offset(j, 300, 45), offset(j, 200, 225), offset(j, 845, 300), offset(j, 300, 120)
        maps = tempfile.TemporaryDirectory()
        self.addCleanup(maps.cleanup)
        nodes = [dict(type='node', id=i, lon=p[0], lat=p[1]) for i, p in ((1, ne), (2, j), (3, sw), (4, nw), (5, se))]
        ways = [dict(type='way', id=10, nodes=[1, 2, 3], tags=dict(name='March Road', highway='primary')),
                dict(type='way', id=11, nodes=([5] if crossing else []) + [2, 4],
                     tags=dict(name='Donald B. Munro Drive', highway='primary'))]
        Path(maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        roads = RoadMap(maps.name)
        return roads, [roads.road('MARCH RD'), roads.road('DONALD B. MUNRO DR')]

    def test_the_only_way_into_a_road_is_followed_and_the_route_book_dir_is_reported(self):
        roads, allowed = self.junction_map(crossing=False)
        moves = [move(7, 'Right', 'MARCH RD', 'SW', 300), move(8, 'Straight', 'DONALD B. MUNRO DR', 'SW', 845)]
        line, length, edges = roads.path(1, 4, allowed, moves=moves, include_edges=True)
        self.assertLess(abs(length - 1145), 3)
        [note] = roads.leg_mismatches(edges, moves)
        self.assertEqual((note['problem'], note['step_seq'], note['dir']), ('direction', 8, 'SW'))
        self.assertLess(abs(note['map_heading'] - 300), 2)

    def test_dir_still_chooses_between_two_ways_into_a_road(self):
        roads, allowed = self.junction_map(crossing=True)
        moves = [move(7, 'Right', 'MARCH RD', 'SW', 300), move(8, 'Straight', 'DONALD B. MUNRO DR', 'SE', 300)]
        line, _ = roads.path(1, 5, allowed, moves=moves)                 # SE picks the SE branch
        wrong = [moves[0], move(8, 'Straight', 'DONALD B. MUNRO DR', 'SW', 845)]
        with self.assertRaises(ValueError):                             # two ways in: a DIR fitting neither fails
            roads.path(1, 4, allowed, moves=wrong)

    def test_a_stop_off_the_first_road_is_explained(self):
        roads = self.roads()
        out = roads.explain_leg(31, 3, ['EXAMPLE ROAD'], [move(2, 'Continue', 'EXAMPLE RD', 'NE', 100)])
        self.assertEqual((out['free_path'], out['start_on_first_road'], out['first_road']),
                         (False, False, 'EXAMPLE RD'))


class NavigationBridgeTest(RegressionCase, unittest.TestCase):
    """Where the route book cannot be followed on the map, navigation bridges the gap and the length decides."""

    def use_map(self, detour_m):
        # Example Road is one-way NE, but the route book drives it SW: only a side lane connects C back to A.
        mid = offset(B, detour_m, 315)
        nodes = [dict(type='node', id=i, lon=p[0], lat=p[1]) for i, p in ((1, A), (2, B), (3, C), (4, mid))]
        ways = [dict(type='way', id=10, nodes=[1, 2, 3], tags=dict(name='Example Road', highway='residential',
                                                                    oneway='yes')),
                dict(type='way', id=11, nodes=[3, 4, 1], tags=dict(name='Side Lane', highway='residential'))]
        Path(self.maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'SW', 200), stop(2, 3, '')])
        self.pin(0, C, 'a')
        self.pin(1, A, 'b')
        self.drain()
        [segment] = self.view()['run']['map']['segments']
        return segment

    def test_a_bridge_within_30_m_of_the_route_book_passes_and_is_shown(self):
        segment = self.use_map(20)                                      # lane 2 x 102 m against 200 m
        self.assertEqual((segment['check_state'], segment['distance_state']), ('PASSED', 'NORMAL'))
        bridge = segment['bridge']
        self.assertEqual((bridge['skipped'], bridge['resume'], bridge['roads']), (['EXAMPLE RD'], None, ['SIDE LANE']))
        self.assertLess(abs(bridge['deviation_m']), 30)
        self.assertGreater(len(bridge['coordinates']), 2)
        self.assertTrue(segment['per_road'][0]['bridged'])
        self.assertEqual([c.kind for c in self.open() if c.blocking], [])

    def test_a_bridge_off_by_more_than_30_m_is_one_click_to_confirm(self):
        segment = self.use_map(60)                                      # lane 2 x 117 m against 200 m
        self.assertEqual(segment['check_state'], 'CONFLICT')
        [c] = self.open('DISTANCE_MISMATCH')                            # both ends confirmed: still listed
        self.assertTrue(json.loads(c.detail_json)['roads'][0]['bridged'])
        accept_conflict(self.engine, 'tester', self.version, c.id, self.revision(), 'ok', {})
        self.assertEqual([x for x in self.open() if x.blocking], [])

    def test_a_long_detour_is_not_bridged(self):
        segment = self.use_map(400)                                     # lane 2 x 412 m: beyond 1.5 x 200 + 200
        self.assertIsNone(segment['bridge'])
        self.assertEqual([c.kind for c in self.open() if c.blocking], ['DISCONNECTED'])


class SchoolDepartureTest(unittest.TestCase):
    """PM run: the school is the first stop. Its position comes from the whole leg to the next stop, as for AM."""

    def build(self, steps, names, oneway=False):
        maps = tempfile.TemporaryDirectory()
        self.addCleanup(maps.cleanup)
        d, b2 = offset(C, 80, 135), offset(A, 150, 45)
        e, gate2 = offset(d, 60, 45), [(SCHOOL[0] + b2[0]) / 2, (SCHOOL[1] + b2[1]) / 2]
        nodes = [dict(type='node', id=i, lon=p[0], lat=p[1]) for i, p in
                 ((1, A), (2, B), (5, b2), (3, C), (4, d), (6, e), (30, GATE), (31, SCHOOL), (32, gate2))]
        nodes.append(dict(type='node', id=99, lon=SCHOOL[0] + .0002, lat=SCHOOL[1] + .0001,
                          tags=dict(amenity='school', name='Demo School')))
        # Two driveways joined by a bus loop; per-road lengths in the route book are off by 18 m each way.
        ways = [dict(type='way', id=10, nodes=[1, 2, 5, 3], tags=dict(name='Example Road', highway='residential')),
                dict(type='way', id=11, nodes=[3, 4], tags=dict(name='Second Street', highway='residential')),
                dict(type='way', id=12, nodes=[4, 6], tags=dict(name='Third Street', highway='residential')),
                dict(type='way', id=20, nodes=[2, 30, 31, 32, 5], tags=dict(highway='service', **({'oneway': 'yes'} if oneway else {})))]
        Path(maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        run = dict(run='SYN.105', steps=steps, stops=[dict(seq=i + 1, name=n, raw=n, time='2:25 PM', students=[])
                                                      for i, n in enumerate(names)])
        RoadMap(maps.name).build(run)
        return run

    def test_school_as_first_stop_is_found_from_the_whole_leg(self):
        from prototype.road_geometry import meters
        run = self.build([stop(1, 1, ''), move(2, 'Continue', 'DEMO SCHOOL ACC', 'SE', 40),
                          move(3, 'Left', 'EXAMPLE RD', 'NE', 118), move(4, 'Right', 'SECOND ST', 'SE', 62),
                          stop(2, 5, '')], ['DEMO SCHOOL ACC', 'SECOND AT THIRD'])
        school = run['stops'][0]['map']
        self.assertEqual((school['status'], school['algorithm_version']),
                         ('distance_inferred_candidate', 'school-whole-departure-candidate-2'))
        self.assertLess(meters(school['coordinates'], offset(B, 40, 315)), 1)   # 40 m in from the right driveway
        self.assertTrue(school['review_required'])
        self.assertEqual([(r['road'], r['expected_m']) for r in school['school_departure']['per_road']],
                         [('EXAMPLE RD', 118), ('SECOND ST', 62)])
        [segment] = run['map']['segments']
        self.assertEqual(segment['status'], 'road_order_candidate')               # 1 -> 2 is routed

    def test_a_leg_that_does_not_fit_gives_no_position(self):
        run = self.build([stop(1, 1, ''), move(2, 'Continue', 'DEMO SCHOOL ACC', 'SE', 40),
                          move(3, 'Left', 'EXAMPLE RD', 'NE', 300), move(4, 'Right', 'SECOND ST', 'SE', 62),
                          stop(2, 5, '')], ['DEMO SCHOOL ACC', 'SECOND AT THIRD'])
        school = run['stops'][0]['map']
        self.assertNotEqual(school['status'], 'distance_inferred_candidate')
        # Both driveways were tried; the review page is told why neither fits.
        self.assertEqual(school['school_inference']['reason'], 'no_candidate')
        self.assertEqual([a['reason'] for a in school['school_inference']['attempts']], ['distance_far', 'distance_far'])

    def test_a_driveway_a_little_outside_the_tolerance_is_kept_for_review(self):
        run = self.build([stop(1, 1, ''), move(2, 'Continue', 'DEMO SCHOOL ACC', 'SE', 40),
                          move(3, 'Left', 'EXAMPLE RD', 'NE', 140), move(4, 'Right', 'SECOND ST', 'SE', 62),
                          stop(2, 5, '')], ['DEMO SCHOOL ACC', 'SECOND AT THIRD'])
        school = run['stops'][0]['map']
        self.assertEqual(school['status'], 'distance_inferred_candidate')
        self.assertTrue(school['school_departure']['outside_tolerance'])
        self.assertTrue(school['distance_review_required'])
        self.assertEqual(school['school_inference']['reason'], 'outside_tolerance')
        self.assertEqual(sorted(a['reason'] for a in school['school_inference']['attempts']), ['distance', 'distance_far'])

    def test_an_entrance_only_driveway_is_not_a_way_out(self):
        # One-way loop: in at the first driveway, out at the second. The route book fits the first one.
        run = self.build([stop(1, 1, ''), move(2, 'Continue', 'DEMO SCHOOL ACC', 'SE', 40),
                          move(3, 'Left', 'EXAMPLE RD', 'NE', 118), move(4, 'Right', 'SECOND ST', 'SE', 62),
                          stop(2, 5, '')], ['DEMO SCHOOL ACC', 'SECOND AT THIRD'], oneway=True)
        reasons = [a['reason'] for a in run['stops'][0]['map']['school_inference']['attempts']]
        self.assertIn('entrance_only', reasons)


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
        self.pin(1, self.end, 'b', action='SAVE_SELECTION')

    def test_each_occurrence_is_checked_in_route_order(self):
        self.drain()
        [segment] = self.segments()
        self.assertEqual(segment.check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        self.assertEqual([(r['road'], r['expected_m'], round(r['matched_m'])) for r in issue['roads']],
                         [('MAIN ST', 150, 100), ('LOOP RD', 200, 300), ('MAIN ST', 150, 100)])

    def test_confirmed_ends_record_the_difference_without_another_confirmation(self):
        self.pin(1, self.end, 'c')  # the person now confirms the second stop as well
        self.drain()
        [segment] = self.segments()
        self.assertEqual(segment.check_state, 'PASSED')
        self.assertEqual(self.open('DISTANCE_MISMATCH'), [])
        edges = json.loads(segment.edges_json)
        self.assertEqual(edges['distance_state'], 'RECORDED')
        self.assertEqual([(r['road'], r['expected_m'], round(r['matched_m']), r['status']) for r in edges['per_road']],
                         [('MAIN ST', 150, 100, 'RECORDED'), ('LOOP RD', 200, 300, 'RECORDED'),
                          ('MAIN ST', 150, 100, 'RECORDED')])

    def test_an_end_not_confirmed_by_a_person_keeps_the_length_listed_and_one_click_settles_it(self):
        self.drain()
        [c] = self.open('DISTANCE_MISMATCH')
        accept_conflict(self.engine, 'tester', self.version, c.id, self.revision(), 'len', {})  # no note needed
        self.assertEqual(self.open('DISTANCE_MISMATCH'), [])
        states = {s['seq']: s['review']['state'] for s in self.view()['run']['stops']}
        self.assertNotEqual(states[2], 'CONFIRMED')  # settling the length never confirms a stop

    def test_a_route_issue_keeps_the_length_listed_even_with_confirmed_ends(self):
        from unittest import mock
        import backend.recheck as recheck
        real = recheck.check_run

        def with_u_turn(roads, data, inputs):
            for inp in inputs.values():
                inp['moves'][1] = dict(inp['moves'][1], action='U-TURN')
            return real(roads, data, inputs)
        self.pin(1, self.end, 'c')
        with mock.patch.object(recheck, 'check_run', with_u_turn):
            self.drain()
        [segment] = self.segments()
        self.assertEqual(segment.check_state, 'CONFLICT')
        self.assertEqual(len(self.open('U_TURN')), 1)
        self.assertEqual(len(self.open('DISTANCE_MISMATCH')), 1)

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


def at_distance(start, metres, bearing):
    """A point exactly `metres` from `start` as measured by the checks themselves."""
    from prototype.road_geometry import meters
    d = metres
    for _ in range(5):
        d *= metres / meters(start, offset(start, d, bearing))
    while meters(start, offset(start, d, bearing)) > metres:  # never a hair over the boundary being tested
        d *= 1 - 1e-12
    return offset(start, d, bearing)


class ThirtyMetreRoadTest(RegressionCase, unittest.TestCase):
    """One 30 m business tolerance per road occurrence, on unrounded values; printed precision plays no part."""

    def run_with(self, book_m, raw=None):
        from prototype.road_geometry import meters
        actual = meters(A, B)
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', actual - book_m, raw),
                                        stop(2, 3, '')])
        self.pin(0, A, 'a')
        self.pin(1, B, 'b', action='SAVE_SELECTION')
        self.drain()
        return self.segments()[0]

    def test_boundaries_on_both_sides(self):
        for delta, state in ((29.99, 'PASSED'), (30, 'PASSED'), (30.01, 'CONFLICT'),
                             (-29.99, 'PASSED'), (-30, 'PASSED'), (-30.01, 'CONFLICT')):
            with self.subTest(delta=delta):
                self.tearDown(); self.setUp()
                self.assertEqual(self.run_with(delta).check_state, state)

    def test_centimetre_differences_need_nothing(self):
        segment = self.run_with(.05, raw='904.36 m')  # printed to the centimetre, 5 cm off
        self.assertEqual(segment.check_state, 'PASSED')
        self.assertEqual(self.open('DISTANCE_MISMATCH'), [])
        [shown] = self.view()['run']['map']['segments']
        self.assertEqual(shown['distance_state'], 'NORMAL')
        [row] = shown['per_road']  # still recorded, viewable in the details
        self.assertEqual((row['status'], row['tolerance_m']), ('NORMAL', 30))
        self.assertAlmostEqual(row['deviation_m'], .05, places=6)

    def test_coarse_printing_does_not_widen_the_tolerance(self):
        segment = self.run_with(40, raw='0.1 km')  # 0.1 km could be +-50 m by rounding; 40 m is still beyond 30
        self.assertEqual(segment.check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        [road] = issue['roads']
        self.assertEqual((road['road'], road['distance_raw'], road['tolerance_m']), ('EXAMPLE RD', ['0.1 km'], 30))
        self.assertAlmostEqual(road['deviation_m'], 40, places=6)

    def test_missing_route_book_distance_is_never_passed(self):
        self.save(['FIRST', 'SECOND'], [stop(1, 1, ''), dict(move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), dist_m=None),
                                        stop(2, 3, '')])
        self.pin(0, A, 'a')
        self.pin(1, B, 'b')
        self.drain()
        self.assertEqual(self.segments()[0].check_state, 'CONFLICT')
        [issue] = [json.loads(c.detail_json) for c in self.open('DISTANCE_MISMATCH')]
        self.assertEqual((issue['incomplete'], issue['reason']), (True, 'route_book_distance_missing'))


class Candidate:
    def __init__(self, position, source='INTERSECTION', reference=False):
        self.lon, self.lat = position
        self.source_type, self.reference_only = source, reference
        self.id, self.label, self.evidence_json, self.input_revision = 'c', '1', '{}', 1


class ThirtyMetrePointTest(unittest.TestCase):
    def test_position_boundaries(self):
        from backend.recheck import point_auto
        for metres, state in ((29.99, 'NORMAL'), (30, 'NORMAL'), (30.01, 'REVIEW')):
            with self.subTest(metres=metres):
                found = point_auto(None, [Candidate(A), Candidate(at_distance(A, metres, 90), 'MAP_REFERENCE', True)])
                self.assertEqual(found['state'], state)
                self.assertAlmostEqual(found['distance_m'], metres, places=6)

    def test_no_reference_is_never_claimed_within_30_m(self):
        from backend.recheck import point_auto
        inferred = point_auto(None, [Candidate(A, 'ROUTE_BOOK_DISTANCE')])
        self.assertEqual((inferred['state'], inferred['reason']), ('REVIEW', 'inferred_without_reference'))
        self.assertNotIn('distance_m', inferred)
        named = point_auto(None, [Candidate(A, 'INTERSECTION')])
        self.assertEqual((named['state'], named['reason']), ('NORMAL', 'located_without_reference'))
        self.assertNotIn('distance_m', named)
        two = point_auto(None, [Candidate(A), Candidate(B)])
        self.assertEqual((two['state'], two['reason']), ('REVIEW', 'multiple_candidates'))


class ExceptionOnlyApprovalTest(RegressionCase, unittest.TestCase):
    """Normal points and segments need no human confirmation; route errors still block whatever the distances."""

    def save_located(self, steps, positions, references):
        stops = [dict(seq=i + 1, name=f'STOP {i + 1}', raw=f'STOP {i + 1}', time='7:00 AM', students=[],
                      map=dict(status='intersection_candidate', coordinates=p, reference_coordinates=r))
                 for i, (p, r) in enumerate(zip(positions, references))]
        run = dict(run='SYN.902', description='AM', steps=steps, stops=stops, checks=dict(ok=True))
        job = dict(owner='tester', sha256='1' * 64, size=1, result=dict(
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            header=dict(route='V99'), runs=[run], generated=[], schema_version='test'))
        self.version = save_run(self.engine, self.cipher, 'tester', 'job2', 0, 'job2', dict(body_group='BIG_YELLOW'),
                                job)['version_id']
        self.points = [s['point_id'] for s in self.view()['run']['stops']]

    def test_normal_run_is_approved_without_any_point_confirmation(self):
        from prototype.road_geometry import meters
        self.save_located([stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', meters(A, B) + 12), stop(2, 3, '')],
                          [A, B], [at_distance(A, 20, 0), at_distance(B, 30, 180)])
        self.drain()  # saving queued the automatic check
        view = self.view()
        self.assertEqual([s['review']['state'] for s in view['run']['stops']], ['AUTO_NORMAL', 'AUTO_NORMAL'])
        self.assertEqual([s['location_state'] for s in view['run']['stops']], ['HAS_CANDIDATES'] * 2)  # not a CONFIRM
        self.assertEqual(self.open(), [c for c in self.open() if not c.blocking])
        receipt = approve(self.engine, 'tester', self.version, self.revision(), 'go', {})
        self.assertEqual(receipt['lifecycle_state'], 'ACTIVE')
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(select(point_decisions)).all(), [])  # nobody was made to decide

    def test_route_error_blocks_even_when_every_distance_is_close(self):
        self.save_located([stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, ''),
                           move(4, 'Continue', 'EXAMPLE RD', 'SW', 100), stop(3, 5, '')],
                          [A, B, A], [A, B, A])
        self.drain()
        [route_error] = self.open('DISCONNECTED')
        from backend.store import StoreError
        with self.assertRaises(StoreError):
            accept_conflict(self.engine, 'tester', self.version, route_error.id, self.revision(), 'r',
                            dict(text='close enough'))
        with self.assertRaises(StoreError) as refused:
            approve(self.engine, 'tester', self.version, self.revision(), 'go', {})
        items = {i['code']: i['ok'] for i in refused.exception.extra['items']}
        self.assertFalse(items['no_blocking_issues'])

    def test_beyond_30_m_position_shows_both_positions_and_either_one_is_confirmed_without_a_note(self):
        far = at_distance(B, 45, 180)
        self.save_located([stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')],
                          [A, B], [A, far])
        self.drain()
        second = self.view()['run']['stops'][1]['review']
        self.assertEqual((second['state'], second['auto']['reason']), ('NEEDS_REVIEW', 'position_offset'))
        self.assertEqual((second['auto']['position'], second['auto']['reference']), (B, far))
        self.assertAlmostEqual(second['auto']['distance_m'], 45, places=6)
        listed = {c['reference_only']: c['id'] for c in self.view()['run']['stops'][1]['candidates']}
        # The person picks one of the two positions; no note is asked for either way.
        decide_point(self.engine, 'tester', self.version, self.points[1], self.revision(), 'c1',
                     dict(action='CONFIRM', candidate_id=listed[True]))
        stop2 = self.view()['run']['stops'][1]
        self.assertEqual((stop2['review']['state'], stop2['map']['coordinates']), ('CONFIRMED', far))
        decide_point(self.engine, 'tester', self.version, self.points[1], self.revision(), 'c2',
                     dict(action='CONFIRM', candidate_id=listed[False]))
        stop2 = self.view()['run']['stops'][1]
        self.assertEqual((stop2['review']['state'], stop2['map']['coordinates']), ('CONFIRMED', B))

    def test_a_far_manual_position_and_other_acceptances_need_no_note(self):
        self.save_located([stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')],
                          [A, B], [A, B])
        moved = at_distance(B, 200, 90)
        decide_point(self.engine, 'tester', self.version, self.points[1], self.revision(), 'm',
                     dict(action='CONFIRM', manual_position=dict(longitude=moved[0], latitude=moved[1]),
                          role='SCHOOL_STOP'))
        self.assertEqual(self.view()['run']['stops'][1]['review']['state'], 'CONFIRMED')

    def test_old_drafts_are_rechecked_after_the_rule_change(self):
        from backend.manage import queue_all_drafts
        self.save_located([stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')],
                          [A, B], [A, B])
        self.drain()
        with write_tx(self.engine) as conn:  # as a draft saved before automatic point checks existed
            conn.execute(version_points.update().where(version_points.c.version_id == self.version)
                         .values(auto_state=None, auto_input_hash=None))
        self.assertEqual({s['review']['state'] for s in self.view()['run']['stops']}, {'NOT_CHECKED'})
        self.assertEqual(queue_all_drafts(self.engine), 1)
        self.drain()
        self.assertEqual({s['review']['state'] for s in self.view()['run']['stops']}, {'AUTO_NORMAL'})

    def test_confirming_a_normal_candidate_needs_no_text(self):
        self.save_located([stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')],
                          [A, B], [A, at_distance(B, 10, 0)])
        candidate = next(c['id'] for c in self.view()['run']['stops'][1]['candidates'] if not c['reference_only'])
        receipt = decide_point(self.engine, 'tester', self.version, self.points[1], self.revision(), 'c',
                               dict(action='CONFIRM', candidate_id=candidate))
        self.assertEqual(receipt['location_state'], 'CONFIRMED')


class LocalUpdateTest(RegressionCase, unittest.TestCase):
    """Confirming the position already used changes nothing on the route: no rerun, and nothing disappears."""
    save_located = ExceptionOnlyApprovalTest.save_located

    def setUp(self):
        super().setUp()
        from prototype.road_geometry import meters
        # Stop 2's candidate is 45 m from its map reference; segment 1 -> 2 is 45 m longer on the map.
        self.save_located([stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', meters(A, B) - 45),
                           stop(2, 3, ''), move(4, 'Continue', 'EXAMPLE RD', 'NE', meters(B, C)), stop(3, 5, '')],
                          [A, B, C], [at_distance(A, 10, 0), at_distance(B, 45, 180), at_distance(C, 10, 0)])
        self.drain()

    def queued(self):
        with self.engine.connect() as conn:
            return conn.execute(select(processing_jobs).where(processing_jobs.c.version_id == self.version,
                                                              processing_jobs.c.state == 'QUEUED')).all()

    def plan(self, index):
        return next(c['id'] for c in self.view()['run']['stops'][index]['candidates'] if not c['reference_only'])

    def reference(self, index):
        return next(c['id'] for c in self.view()['run']['stops'][index]['candidates'] if c['reference_only'])

    def decide(self, index, key, **body):
        return decide_point(self.engine, 'tester', self.version, self.points[index], self.revision(), key, body)

    def snapshot(self):
        view = self.view()
        return ([(s['review']['state'], s['review']['updating']) for s in view['run']['stops']],
                [(s['check_current'], s['distance_state']) for s in view['run']['map']['segments']])

    def test_confirming_the_checked_position_keeps_everything_else_and_reruns_nothing(self):
        states, segments = self.snapshot()
        self.assertEqual(states, [('AUTO_NORMAL', False), ('NEEDS_REVIEW', False), ('AUTO_NORMAL', False)])
        self.assertEqual(segments, [(True, 'REVIEW'), (True, 'NORMAL')])
        [length] = self.open('DISTANCE_MISMATCH')
        self.decide(1, 'c2', action='CONFIRM', candidate_id=self.plan(1))
        self.assertEqual(self.queued(), [])
        states, segments = self.snapshot()
        self.assertEqual(states, [('AUTO_NORMAL', False), ('CONFIRMED', False), ('AUTO_NORMAL', False)])
        self.assertEqual(segments, [(True, 'REVIEW'), (True, 'NORMAL')])
        self.assertEqual([c.id for c in self.open('DISTANCE_MISMATCH')], [length.id])  # stop 1 is only automatic
        # Stop 1 confirmed at its own position too: the difference is recorded at once, still without a rerun.
        self.decide(0, 'c1', action='CONFIRM', candidate_id=self.plan(0))
        self.assertEqual(self.queued(), [])
        self.assertEqual(self.open('DISTANCE_MISMATCH'), [])
        self.assertEqual(self.snapshot()[1], [(True, 'RECORDED'), (True, 'NORMAL')])
        self.assertEqual(self.segments()[0].check_state, 'PASSED')
        # Reopening stop 1 lists the difference again, with both lengths, without a rerun.
        self.decide(0, 'r1', action='REOPEN')
        self.assertEqual(self.queued(), [])
        [again] = self.open('DISTANCE_MISMATCH')
        self.assertEqual(len(json.loads(again.detail_json)['roads']), 1)
        self.assertEqual(self.snapshot()[1], [(True, 'REVIEW'), (True, 'NORMAL')])

    def test_a_different_position_rechecks_its_own_segments_and_keeps_items_listed_meanwhile(self):
        [length] = self.open('DISTANCE_MISMATCH')
        self.decide(1, 'm2', action='CONFIRM', candidate_id=self.reference(1))
        self.assertEqual(len(self.queued()), 1)
        states, segments = self.snapshot()
        self.assertEqual(states, [('AUTO_NORMAL', False), ('CONFIRMED', False), ('AUTO_NORMAL', False)])
        self.assertEqual([current for current, _ in segments], [False, False])  # the two segments through stop 2
        self.assertEqual([c.id for c in self.open('DISTANCE_MISMATCH')], [length.id])  # kept until replaced
        self.drain()
        self.assertEqual([current for current, _ in self.snapshot()[1]], [True, True])


class LocationLibraryTest(RegressionCase, unittest.TestCase):
    """Positions a person confirmed are offered first on other Runs; a person still confirms them there."""

    def save_named(self, run_id, names, key, positions=None, heading='NE'):
        stops = [dict(seq=i + 1, name=n, raw=n, time='7:00 AM', students=[]) for i, n in enumerate(names)]
        for s, p in zip(stops, positions or []):
            if p:
                s['map'] = dict(status='intersection_candidate', coordinates=p)
        steps = [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', heading, 100), stop(2, 3, '')]
        run = dict(run=run_id, description='AM', steps=steps, stops=stops, checks=dict(ok=True))
        job = dict(owner='tester', sha256=key[0] * 64, size=1, result=dict(
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            header=dict(route='V99'), runs=[run], generated=[], schema_version='test'))
        self.version = save_run(self.engine, self.cipher, 'tester', key, 0, key, dict(body_group='BIG_YELLOW'),
                                job)['version_id']
        self.points = [s['point_id'] for s in self.view()['run']['stops']]
        return self.version

    def test_keys_ignore_spelling_and_order_but_not_the_place(self):
        from backend.location_library import match_key
        self.assertEqual(match_key('St Isabel School Acc (65) (C)'), match_key('ST ISABEL SCHOOL ACCESS'))
        self.assertEqual(match_key('1030 Old Carp Road'), match_key('1030 OLD CARP RD.'))
        self.assertNotEqual(match_key('1030 OLD CARP RD'), match_key('1032 OLD CARP RD'))
        self.assertEqual(match_key('INVENTION AT VIBERT DOUGLAS', 'NE'), match_key('VIBERT DOUGLAS & INVENTION', 'NE'))
        self.assertNotEqual(match_key('INVENTION AT VIBERT DOUGLAS', 'NE'), match_key('INVENTION AT VIBERT DOUGLAS', 'SW'))

    def test_a_confirmed_school_is_offered_first_on_another_run_and_still_needs_one_confirmation(self):
        from backend.manage import build_location_library
        first = self.save_named('SYN.910', ['ST ISABEL SCHOOL ACC', '1030 OLD CARP RD'], 'a')
        school = at_distance(A, 12, 90)
        self.pin(0, school, 'c')                       # a person confirms the school on the first Run
        second = self.save_named('SYN.911', ['St Isabel School Access (65)', '9 OTHER ST'], 'b')
        stops = self.view()['run']['stops']
        [offered] = [c for c in stops[0]['candidates'] if c['library']]
        self.assertEqual(offered['coordinates'], school)
        self.assertEqual(stops[0]['candidates'][0]['id'], offered['id'])          # shown first
        self.assertEqual([c for c in stops[1]['candidates'] if c['library']], [])  # different place: nothing
        self.drain()
        review = self.view()['run']['stops'][0]['review']
        self.assertEqual((review['state'], review['auto']['reason']), ('NEEDS_REVIEW', 'library_without_own_position'))
        self.assertNotEqual(self.view()['run']['stops'][0]['location_state'], 'CONFIRMED')  # never automatic
        decide_point(self.engine, 'tester', second, self.points[0], self.revision(), 'ok',
                     dict(action='CONFIRM', candidate_id=offered['id']))
        self.assertEqual(self.view()['run']['stops'][0]['review']['state'], 'CONFIRMED')
        # Rebuilding is safe and offers nothing twice.
        self.assertEqual(build_location_library(self.engine)['points_offered'], 0)
        self.assertNotEqual(first, second)

    def library_review(self, own, heading='NE'):
        self.save_named('SYN.930', ['ST ISABEL SCHOOL ACC', '1030 OLD CARP RD'], 'a')
        self.pin(0, A, 'c')
        self.save_named('SYN.931', ['ST ISABEL SCHOOL ACC', '9 OTHER ST'], 'b', positions=[own, B], heading=heading)
        self.drain()
        stop1 = self.view()['run']['stops'][0]
        return stop1['review']['state'], stop1['review']['auto']['reason'], stop1['location_state']

    def test_library_position_agreeing_with_this_run_is_normal_without_a_click(self):
        self.assertEqual(self.library_review(at_distance(A, 29.99, 90)), ('AUTO_NORMAL', 'library_agrees', 'HAS_CANDIDATES'))

    def test_library_position_beyond_30_m_waits_for_a_person(self):
        self.assertEqual(self.library_review(at_distance(A, 30.01, 90))[:2], ('NEEDS_REVIEW', 'library_offset'))

    def test_library_position_from_another_direction_waits_for_a_person(self):
        self.assertEqual(self.library_review(at_distance(A, 5, 90), heading='SW')[:2],
                         ('NEEDS_REVIEW', 'library_direction_differs'))

    def test_the_same_point_from_another_direction_is_normal(self):
        # Library and this Run's own position are one point (e.g. the intersection node): neither says which
        # side the bus stops on, so the other travel direction is noted, not asked (owner, 2026-12-10).
        self.assertEqual(self.library_review(at_distance(A, 0.5, 90), heading='SW')[:2],
                         ('AUTO_NORMAL', 'library_same_point'))

    def test_a_point_just_beside_it_from_another_direction_still_waits(self):
        self.assertEqual(self.library_review(at_distance(A, 1.5, 90), heading='SW')[:2],
                         ('NEEDS_REVIEW', 'library_direction_differs'))

    def preview(self, run):
        """An upload preview of run, exactly as the app builds it after the organisation check."""
        from backend.route_pipeline import build_maps, mark_library_choices, preview_inputs
        parsed = dict(header=dict(route='V99'), runs=[run])
        positions, choices = preview_inputs(self.engine, 'tester', 'OSTA', 'VOYAGO', parsed)
        build_maps(parsed, positions)
        mark_library_choices(parsed, choices)
        return positions

    def test_upload_preview_offers_the_library_position_first(self):
        self.save_named('SYN.940', ['ST ISABEL SCHOOL ACC', '1030 OLD CARP RD'], 'a')
        self.pin(0, A, 'c')                                  # confirmed on a saved Run: now in the library
        stops = [dict(seq=1, name='St Isabel School Access (65)', raw='St Isabel School Access (65)', students=[]),
                 dict(seq=2, name='9 OTHER ST', raw='9 OTHER ST', students=[])]
        # The route book reaches stop 2 on a road the map does not have, so even the route book cannot place it.
        run = dict(run='SYN.941', steps=[stop(1, 1, ''), move(2, 'Continue', 'NOWHERE RD', 'NE', 100), stop(2, 3, '')],
                   stops=stops)
        positions = self.preview(run)
        self.assertEqual({k: list(v) for k, v in positions.items()}, {'SYN.941': [1]})   # only the school
        school = run['stops'][0]['map']
        self.assertEqual((school['status'], school['source']), ('fixed_position', 'library'))
        self.assertEqual(school['coordinates'], A)
        self.assertIn('original_location', school)
        # The next stop cannot be located and the leg is not routed, but the library position stays shown.
        self.assertNotIn('coordinates', run['stops'][1]['map'])
        self.assertEqual(run['stops'][1]['map']['inference_error'], 'route_book_road_not_in_map')
        self.assertNotIn('coordinates', run['map']['segments'][0])
        # Saving the preview offers the library position once, as for any draft.
        job = dict(owner='tester', sha256='e' * 64, size=1, result=dict(
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            header=dict(route='V99'), runs=[dict(run, description='AM', checks=dict(ok=True))], generated=[],
            schema_version='test'))
        self.version = save_run(self.engine, self.cipher, 'tester', 'e', 0, 'e', dict(body_group='BIG_YELLOW'),
                                job)['version_id']
        offered = [c for c in self.view()['run']['stops'][0]['candidates'] if c['library']]
        self.assertEqual([c['coordinates'] for c in offered], [A])

    def test_preview_and_recheck_place_stops_and_route_legs_the_same_way(self):
        # Both stops confirmed on one Run; a second Run with the same stops is previewed, then saved and checked.
        names = ['ST ISABEL SCHOOL ACC', '1030 OLD CARP RD']
        self.save_named('SYN.960', names, 'a')
        self.pin(0, A, 'c1')
        self.pin(1, C, 'c2')
        def fresh():
            return dict(run='SYN.961', description='AM', checks=dict(ok=True),
                        steps=[stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')],
                        stops=[dict(seq=i + 1, name=n, raw=n, time='7:00 AM', students=[]) for i, n in enumerate(names)])
        run = fresh()
        self.preview(run)
        preview_line = run['map']['segments'][0]['coordinates']
        self.assertEqual([s['map']['coordinates'] for s in run['stops']], [A, C])
        job = dict(owner='tester', sha256='f' * 64, size=1, result=dict(
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            header=dict(route='V99'), runs=[run], generated=[], schema_version='test'))
        self.version = save_run(self.engine, self.cipher, 'tester', 'f', 0, 'f', dict(body_group='BIG_YELLOW'),
                                job)['version_id']
        self.drain()
        [segment] = self.segments()
        self.assertEqual(json.loads(segment.geometry_json), preview_line)     # one pipeline, one result

    def test_preview_keeps_the_confirmed_position_of_an_unchanged_stop(self):
        names = ['ST ISABEL SCHOOL ACC', '1030 OLD CARP RD']
        self.save_named('SYN.970', names, 'a')                  # the person's own draft is the baseline
        self.pin(1, C, 'c2')
        run = dict(run='SYN.970', description='AM', steps=[stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 100), stop(2, 3, '')],
                   stops=[dict(seq=i + 1, name=n, raw=n, time='7:00 AM', students=[]) for i, n in enumerate(names)])
        positions = self.preview(run)
        self.assertEqual(positions['SYN.970'][2]['source'], 'carried')        # carried comes before the library
        self.assertEqual(run['stops'][1]['map']['coordinates'], C)

    def test_preview_without_the_organisation_in_the_database_still_builds_the_map(self):
        from backend.route_pipeline import build_maps, preview_inputs
        parsed = dict(header=dict(route='V99'), runs=[dict(run='SYN.980', steps=[stop(1, 1, ''), stop(2, 2, '')],
                                                             stops=[dict(seq=1, name='X'), dict(seq=2, name='Y')])])
        self.assertEqual(preview_inputs(self.engine, 'tester', 'NO-SUCH', 'VOYAGO', parsed), ({}, {}))
        build_maps(parsed)
        self.assertIn('map', parsed['runs'][0])

    def test_reopening_retires_the_entry(self):
        from backend.location_library import apply
        self.save_named('SYN.920', ['ST ISABEL SCHOOL ACC', '1030 OLD CARP RD'], 'a')
        self.pin(0, A, 'c')
        decide_point(self.engine, 'tester', self.version, self.points[0], self.revision(), 'r', dict(action='REOPEN'))
        self.save_named('SYN.921', ['ST ISABEL SCHOOL ACC', '9 OTHER ST'], 'b')
        self.assertEqual([c for c in self.view()['run']['stops'][0]['candidates'] if c['library']], [])
        with write_tx(self.engine) as conn:
            self.assertEqual(apply(conn, 'no-such-version'), [])


class RouteUpdateTest(RegressionCase, unittest.TestCase):
    """PRD 6.0 / 6.3: an upload that changes a route in use lists the differences; the person keeps or updates."""

    def upload(self, job_id, key, time2='7:05 AM', students2=0, decision=None, names2=None, time1='7:00 AM',
               run_id='SYN.950', login='tester', seen=None, extra=None, compare_only=False):
        from prototype.road_geometry import meters
        stops = [dict(seq=1, name='MAIN AT FIRST', raw='MAIN AT FIRST', time=time1, students=[],
                      map=dict(status='intersection_candidate', coordinates=A, reference_coordinates=at_distance(A, 10, 0))),
                 dict(seq=2, name='MAIN AT SECOND', raw='MAIN AT SECOND', time=time2,
                      students=[dict(name=n, grade='JK', flags=['met_at_bus'], notes=[])
                                for n in (names2 or ['Example, Fictional'] * students2)],
                      map=dict(status='intersection_candidate', coordinates=B, reference_coordinates=at_distance(B, 10, 0)))]
        steps = [stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', meters(A, B)), stop(2, 3, '')]
        run = {**dict(run=run_id, description='AM', steps=steps, stops=stops, checks=dict(ok=True)), **(extra or {})}
        job = dict(owner=login, sha256=job_id[-1] * 64, size=1, result=dict(
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            header=dict(route='V99'), runs=[run], generated=[], schema_version='test'))
        if decision is not None and seen is None:  # like the page: choose against the differences just shown
            shown = save_run(self.engine, self.cipher, login, job_id, 0, key + '-look',
                             dict(body_group='BIG_YELLOW'), job)
            seen = shown['differences']['baseline_version_id']
        return save_run(self.engine, self.cipher, login, job_id, 0, key,
                        dict(body_group='BIG_YELLOW', decision=decision, baseline_version_id=seen), job,
                        compare_only=compare_only)

    def versions(self):
        with self.engine.connect() as conn:
            return conn.execute(select(trip_versions).order_by(trip_versions.c.version_no)).all()

    def setUp(self):
        super().setUp()
        first = self.upload('job-1', 'a')
        self.assertEqual(first['outcome'], 'CREATED')
        self.version = first['version_id']
        self.points = [s['point_id'] for s in self.view()['run']['stops']]
        self.drain()
        first_stop = next(c['id'] for c in self.view()['run']['stops'][0]['candidates'] if not c['reference_only'])
        decide_point(self.engine, 'tester', self.version, self.points[0], self.revision(), 'c',
                     dict(action='CONFIRM', candidate_id=first_stop))
        self.drain()
        self.assertEqual(approve(self.engine, 'tester', self.version, self.revision(), 'go', {})['lifecycle_state'],
                         'ACTIVE')
        self.active = self.version

    def test_automatic_compare_exposes_changes_without_saving_an_update(self):
        shown = self.upload('compare-2', 'compare', time2='7:09 AM', students2=2, compare_only=True)
        self.assertEqual(shown['outcome'], 'NEEDS_DECISION')
        self.assertEqual(shown['differences']['baseline_version_id'], self.active)
        self.assertEqual(shown['differences']['counts']['changed'], 1)
        self.assertEqual(len(self.versions()), 1)
        saved = self.upload('compare-2', 'update-after-compare', time2='7:09 AM', students2=2,
                            decision='UPDATE', seen=self.active)
        self.assertEqual(saved['outcome'], 'CREATED')
        self.assertEqual(len(self.versions()), 2)

    def test_changes_are_listed_and_nothing_is_created_before_the_choice(self):
        shown = self.upload('job-2', 'b', time2='7:09 AM', students2=2)
        self.assertEqual(shown['outcome'], 'NEEDS_DECISION')
        self.assertIsNone(shown['version_id'])
        self.assertEqual(len(self.versions()), 1)
        d = shown['differences']
        self.assertEqual(d['counts'], dict(same=1, changed=1, added=0, removed=0))
        changed = next(r for r in d['stops'] if r['status'] == 'changed')
        self.assertEqual(changed['changes'], ['time', 'students'])
        self.assertEqual((changed['old']['time'], changed['new']['time']), ('7:05 AM', '7:09 AM'))
        self.assertEqual(changed['new']['students'], dict(total=2, met_at_bus=dict(JK=2, SK=0, OTHER=0)))
        self.assertNotIn('Fictional', json.dumps(shown))       # counts only, never names

    def test_run_comment_change_is_listed_and_stored_encrypted_without_its_text(self):
        secret = 'FICTIONAL PERSON NEEDS EPIPEN'
        r = self.upload('job-c', 'c1', extra=dict(comments=[secret]))
        self.assertEqual(r['outcome'], 'NEEDS_DECISION')
        self.assertEqual(r['differences']['header'], [dict(field='run_notes', old=0, new=1, hidden=True)])
        self.assertNotIn(secret, json.dumps(r))
        updated = self.upload('job-c', 'c2', extra=dict(comments=[secret]), decision='UPDATE')
        draft = updated['version_id']
        from backend.db.schema import version_run_notes
        from backend.store import run_notes
        with self.engine.connect() as conn:
            row = conn.execute(select(version_run_notes).where(version_run_notes.c.version_id == draft)).one()
            self.assertNotIn(secret.encode(), row.enc_note)
            self.assertEqual(run_notes(conn, self.cipher, draft), [secret])
        self.assertNotIn(secret, json.dumps(version_view(self.engine, 'tester', draft)))
        # Same comment against the draft that holds it: no difference; a changed one is flagged again.
        again = self.upload('job-d', 'd1', extra=dict(comments=[secret]), compare_only=True)
        self.assertNotIn('run_notes', [h['field'] for h in (again.get('differences') or {}).get('header', [])])

    def test_revision_keeps_run_comments(self):
        from backend.approval import create_revision
        from backend.store import _write_run_notes, run_notes
        with write_tx(self.engine) as conn:
            _write_run_notes(conn, self.cipher, self.version, ['FICTIONAL COMMENT'])
        revision = create_revision(self.engine, self.cipher, 'tester', self.version, 'rev')['version_id']
        with self.engine.connect() as conn:
            self.assertEqual(run_notes(conn, self.cipher, revision), ['FICTIONAL COMMENT'])

    def test_same_count_but_different_riders_is_flagged_without_saying_who(self):
        base = self.upload('job-2', 'b', names2=['Example, Fictional'])          # baseline rider
        made = self.upload('job-2', 'b2', names2=['Example, Fictional'], decision='UPDATE')
        self.version = made['version_id']
        self.assertEqual(base['outcome'], 'NEEDS_DECISION')
        shown = self.upload('job-3', 'c', names2=['Other, Synthetic'])
        self.assertEqual(shown['differences']['baseline'], 'ACTIVE')
        changed = next(r for r in shown['differences']['stops'] if r['status'] == 'changed')
        self.assertIn('students', changed['changes'])                               # 0 -> 1 against version 1
        self.assertNotIn('Synthetic', json.dumps(shown))
        from backend.run_diff import diff as run_diff
        with self.engine.connect() as conn:
            draft = conn.execute(select(trip_versions).where(trip_versions.c.id == made['version_id'])).first()
            run = dict(run='SYN.950', steps=[stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'NE', 1), stop(2, 3, '')],
                       stops=[dict(seq=1, raw='MAIN AT FIRST', time='7:00 AM', students=[]),
                              dict(seq=2, raw='MAIN AT SECOND', time='7:05 AM',
                                   students=[dict(name='Other, Synthetic', grade='JK', flags=['met_at_bus'], notes=[])])])
            out, _ = run_diff(conn, draft, {}, run, self.cipher)
        second = out['stops'][1]
        self.assertEqual(second['changes'][:1], ['student_list'])                   # same count, other rider
        self.assertNotIn('Synthetic', json.dumps(out))

    def test_a_time_change_keeps_the_confirmed_position(self):
        self.upload('job-2', 'b', time1='7:01 AM')
        made = self.upload('job-2', 'b2', time1='7:01 AM', decision='UPDATE')
        self.version = made['version_id']
        self.drain()
        first = self.view()['run']['stops'][0]['review']
        self.assertEqual(first['auto']['reason'], 'unchanged_from_active')

    def test_own_draft_is_the_baseline_when_nothing_is_published_and_others_drafts_are_not(self):
        from backend.db import new_id as nid, utcnow as now
        from backend.db.schema import users
        with write_tx(self.engine) as conn:
            conn.execute(users.insert().values(id=nid(), login='someone', created_at=now()))
        theirs = self.upload('job-4', 'd', run_id='SYN.960', login='someone')
        self.assertEqual(theirs['outcome'], 'CREATED')
        mine = self.upload('job-5', 'e', run_id='SYN.960')
        self.assertEqual(mine['outcome'], 'CREATED')                                # their draft is not shown
        again = self.upload('job-6', 'f', run_id='SYN.960', time2='7:30 AM')
        self.assertEqual((again['outcome'], again['differences']['baseline']), ('NEEDS_DECISION', 'OWN_DRAFT'))
        kept = self.upload('job-6', 'f2', run_id='SYN.960', time2='7:30 AM', decision='KEEP')
        self.assertEqual((kept['outcome'], kept['version_id']), ('KEPT', mine['version_id']))

    def test_a_choice_made_against_an_older_baseline_is_shown_again_not_applied(self):
        shown = self.upload('job-2', 'b', time2='7:09 AM')
        self.assertEqual(shown['differences']['baseline_version_id'], self.active)
        # Meanwhile a newer version is published.
        made = self.upload('job-3', 'c', time2='7:06 AM', decision='UPDATE')
        self.version = made['version_id']
        self.drain()
        self.assertEqual(approve(self.engine, 'tester', self.version, self.revision(), 'go2',
                                 dict(expected_active_version_id=self.active))['lifecycle_state'],
                         'ACTIVE')
        before = len(self.versions())
        for choice in ('UPDATE', 'KEEP'):
            again = self.upload('job-2', 'b-' + choice, time2='7:09 AM', decision=choice, seen=self.active)
            self.assertEqual((again['outcome'], again['baseline_changed']), ('NEEDS_DECISION', True))
            self.assertEqual(again['differences']['baseline_version_id'], made['version_id'])
            self.assertEqual(len(self.versions()), before)                     # nothing created or kept
        with self.engine.connect() as conn:
            run = conn.execute(select(upload_runs).where(upload_runs.c.processing_job_id == 'job-2')).first()
        self.assertEqual((run.outcome, run.resolved_version_id, run.workspace_version_id), ('PENDING', None, None))
        done = self.upload('job-2', 'b-ok', time2='7:09 AM', decision='UPDATE', seen=made['version_id'])
        self.assertEqual(done['outcome'], 'CREATED')
        draft = next(v for v in self.versions() if v.id == done['version_id'])
        self.assertEqual(draft.base_version_id, made['version_id'])
        with self.assertRaises(StoreError):
            self.upload('job-2', 'b-none', time2='7:09 AM', decision='KEEP', seen='')

    def test_same_route_printed_elsewhere_in_a_route_book_is_still_the_same(self):
        moved = self.upload('job-2', 'b', extra=dict(page_start=7, parser_issue_count=3, checks=dict(ok=False)))
        self.assertEqual((moved['outcome'], moved['version_id']), ('REUSED_FROZEN', self.active))
        from backend.store import source_content_hash
        stops = [dict(seq=1, raw='X', page=4)]
        self.assertEqual(source_content_hash({}, dict(stops=stops, page_start=4)),
                         source_content_hash({}, dict(stops=[dict(seq=1, raw='X', page=9)], page_start=9)))
        self.assertNotEqual(source_content_hash({}, dict(stops=stops)),
                            source_content_hash({}, dict(stops=[dict(seq=1, raw='Y', page=4)])))

    def test_matching_a_superseded_version_is_compared_not_reused(self):
        made = self.upload('job-2', 'b', time2='7:06 AM', decision='UPDATE')
        self.version = made['version_id']
        self.drain()
        approve(self.engine, 'tester', self.version, self.revision(), 'go2',
                dict(expected_active_version_id=self.active))
        old = self.upload('job-3', 'c')                                       # same content as version 1
        self.assertEqual(old['outcome'], 'NEEDS_DECISION')
        d = old['differences']
        self.assertEqual((d['baseline'], d['baseline_version_id']), ('ACTIVE', made['version_id']))
        self.assertEqual(d['same_as'], dict(version_no=1, lifecycle_state='SUPERSEDED'))
        kept = self.upload('job-3', 'c2', decision='KEEP')
        self.assertEqual((kept['outcome'], kept['version_id']), ('KEPT', made['version_id']))

    def test_replacing_a_draft_moves_the_old_one_to_history(self):
        from backend.store import library
        first = self.upload('job-2', 'b', time2='7:06 AM', decision='UPDATE')       # draft 1 for the route in use
        second = self.upload('job-3', 'c', time2='7:07 AM', decision='UPDATE')      # replaces it
        self.assertEqual(second['outcome'], 'CREATED')
        old = next(v for v in self.versions() if v.id == first['version_id'])
        self.assertIsNotNone(old.archived_at)
        self.assertEqual(old.replaced_by_version_id, second['version_id'])
        [card] = [c for c in library(self.engine, 'tester') if c['run'] == 'SYN.950']
        self.assertEqual([d['version_id'] for d in card['drafts']], [second['version_id']])   # only one to review
        self.assertEqual([a['version_id'] for a in card['archived']], [first['version_id']])  # kept as history
        self.assertEqual(card['active']['version_id'], self.active)                          # still in use
        # History is read-only: no decisions, no approval, no checks.
        self.version = first['version_id']
        view = self.view()
        self.assertFalse(view['version']['editable'])
        self.assertIsNotNone(view['version']['archived_at'])
        with self.assertRaises(StoreError) as refused:
            decide_point(self.engine, 'tester', self.version, view['run']['stops'][0]['point_id'],
                         view['version']['draft_revision'], 'x', dict(action='REOPEN'))
        self.assertEqual(refused.exception.code, 'version_archived')
        with self.assertRaises(StoreError) as refused:
            approve(self.engine, 'tester', self.version, view['version']['draft_revision'], 'x2', {})
        self.assertEqual(refused.exception.code, 'version_archived')
        # Approving the new draft replaces the version in use; the archived draft stays history.
        self.version = second['version_id']
        self.drain()
        approve(self.engine, 'tester', self.version, self.revision(), 'go3', dict(expected_active_version_id=self.active))
        states = {v.id: (v.lifecycle_state, v.archived_at is not None) for v in self.versions()}
        self.assertEqual(states[self.active], ('SUPERSEDED', False))
        self.assertEqual(states[second['version_id']], ('ACTIVE', False))
        self.assertEqual(states[first['version_id']], ('DRAFT', True))

    def test_cleanup_archives_drafts_left_in_review_before_the_fix(self):
        from backend.manage import archive_replaced_drafts
        first = self.upload('job-2', 'b', time2='7:06 AM', decision='UPDATE')
        second = self.upload('job-3', 'c', time2='7:07 AM', decision='UPDATE')
        with write_tx(self.engine) as conn:   # the state the bug left behind: both drafts in review
            conn.execute(trip_versions.update().where(trip_versions.c.id == first['version_id'])
                         .values(archived_at=None, replaced_by_version_id=None))
        listed = archive_replaced_drafts(self.engine)
        self.assertEqual(listed, dict(applied=False, drafts=[dict(run='SYN.950', archived_version_no=2, kept_version_no=3)]))
        self.assertIsNone(next(v for v in self.versions() if v.id == first['version_id']).archived_at)   # list only
        archive_replaced_drafts(self.engine, apply=True)
        old = next(v for v in self.versions() if v.id == first['version_id'])
        self.assertEqual(old.replaced_by_version_id, second['version_id'])
        self.assertEqual(archive_replaced_drafts(self.engine, apply=True)['drafts'], [])             # safe to rerun

    def test_keep_leaves_the_version_in_use_untouched(self):
        self.upload('job-2', 'b', time2='7:09 AM')
        kept = self.upload('job-2', 'b2', time2='7:09 AM', decision='KEEP')
        self.assertEqual((kept['outcome'], kept['version_id']), ('KEPT', self.active))
        self.assertEqual([(v.id, v.lifecycle_state) for v in self.versions()], [(self.active, 'ACTIVE')])

    def test_update_creates_a_draft_and_unchanged_stops_keep_the_confirmed_position(self):
        self.upload('job-2', 'b', time2='7:09 AM')
        made = self.upload('job-2', 'b2', time2='7:09 AM', decision='UPDATE')
        self.assertEqual(made['outcome'], 'CREATED')
        draft = next(v for v in self.versions() if v.id == made['version_id'])
        self.assertEqual((draft.base_version_id, draft.content_state), (self.active, 'DRAFT'))
        self.version = made['version_id']
        self.drain()
        first, second = self.view()['run']['stops']
        self.assertEqual((first['review']['state'], first['review']['auto']['reason']),
                         ('AUTO_NORMAL', 'unchanged_from_active'))
        self.assertEqual(first['location_state'], 'HAS_CANDIDATES')          # not written as a new confirmation
        self.assertEqual(second['review']['auto']['reason'], 'within_tolerance')  # changed stop: checked afresh
        self.assertFalse(any(c['source_type'] == 'INHERITED' for c in second['candidates']))
        self.assertEqual(self.active, [v.id for v in self.versions() if v.lifecycle_state == 'ACTIVE'][0])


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
        self.pin(1, SCHOOL, 'b', action='SAVE_SELECTION')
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
        for c in [c for c in self.open() if c.blocking]:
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
        # Stop 1 was offered the route-book position back from stop 2 (100 m), so A is flagged as well.
        self.assertEqual(sorted(c.object_id for c in self.open('BASELINE_CHANGED')), sorted(self.points))

    def test_change_while_the_job_runs_keeps_dependant_work(self):
        self.pin(0, A, 'a')

        def factory():
            self.vehicle('v2')
            return self.roads()

        run_once(self.engine, factory)
        self.drain()
        # Stop 1 was offered the route-book position back from stop 2 (100 m), so A is flagged as well.
        self.assertEqual(sorted(c.object_id for c in self.open('BASELINE_CHANGED')), sorted(self.points))
        with self.engine.connect() as conn:
            row = conn.execute(select(version_points).where(version_points.c.id == self.points[1])).one()
        self.assertEqual([row.selected_lon, row.selected_lat], C)  # never moved


if __name__ == '__main__':
    unittest.main()
