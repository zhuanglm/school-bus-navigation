"""Route number: lenient header, fallback from Run descriptions, typed on the upload page. Synthetic data."""
import unittest

from sqlalchemy import select

from backend.db.schema import trips
from backend.parser_worker import route_fallback
from backend.store import StoreError, save_run, version_view
from storage_helpers import StorageCase, make_cipher


class RouteFallbackTest(unittest.TestCase):
    def test_one_route_named_by_every_description(self):
        runs = [dict(description='V06 SAMPLE AM'), dict(description='V06 SAMPLE PM'), dict(description=None)]
        self.assertEqual(route_fallback({}, runs), dict(route='V06', route_source='run_description'))

    def test_header_route_wins_and_disagreement_stays_empty(self):
        self.assertEqual(route_fallback(dict(route='V44'), [dict(description='V06 X')]), dict(route='V44'))
        self.assertEqual(route_fallback({}, [dict(description='V06 X'), dict(description='V07 Y')]), {})
        self.assertEqual(route_fallback({}, [dict(description='AM SAMPLE')]), {})


class ManualRouteTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()

    def tearDown(self):
        self.drop_db()

    def job(self, header):
        stops = [dict(seq=1, raw='1 A ST', name='1 A ST', time='7:00 AM', load=0, students=[], map={}),
                 dict(seq=2, raw='9 D ST', name='9 D ST', time='7:09 AM', load=0, students=[], map={})]
        steps = [dict(kind='stop', seq=1, step_seq=1), dict(kind='move', action='Continue', road='A ST', dir='N',
                 dist='0.2 km', dist_m=200.0, step_seq=2, between_stops=[1, 2]), dict(kind='stop', seq=2, step_seq=3)]
        run = dict(run='TST.001', description='AM TEST', stops=stops, steps=steps, checks=dict(ok=True, issues=[]),
                   map=dict(segments=[]))
        return dict(owner='tester', sha256='b' * 64, size=10, result=dict(
            schema_version='preview-0.1', header=header, generated=[], runs=[run],
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            upload_preferences=dict(vehicle_body_group='UNKNOWN', wheelchair_accessible=None)))

    def save(self, key, route=None, job_id='job-r'):
        choice = dict(body_group='UNKNOWN', wheelchair_accessible=None)
        if route is not None:
            choice['route'] = route
        return save_run(self.engine, make_cipher(), 'tester', job_id, 0, key, choice, self.job(dict(operator='Voyago')))

    def test_missing_route_must_be_typed(self):
        with self.assertRaises(StoreError) as e:
            self.save('a')
        self.assertEqual((e.exception.code, e.exception.status), ('route_required', 422))
        with self.assertRaises(StoreError) as e:
            self.save('b', route='V0 6!')
        self.assertEqual(e.exception.code, 'invalid_route')
        receipt = self.save('c', route=' v06 ')
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(select(trips.c.main_route)).scalars().all(), ['V06'])
        self.assertEqual(version_view(self.engine, 'tester', receipt['version_id'])['version']['main_route'], 'V06')


if __name__ == '__main__':
    unittest.main()
