"""PR 2 browser flow: upload, save one Run, reopen it from the library, open a stop, change the vehicle."""
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from werkzeug.serving import make_server

import io
import json
import math
import time

from sqlalchemy import select

from backend.app import create_app
from backend.db import new_id, utcnow, write_tx
from backend.db.schema import point_candidates, version_points
from backend.demo_pdf import demo_pdf
from backend.map_builder import RoadMap
from backend.recheck import run_forever
from storage_helpers import StorageCase, make_cipher

ROOT = Path(__file__).resolve().parents[1]


def playwright_available():
    if not shutil.which('node'):
        return False
    return subprocess.run(['node', '-e', "require('playwright')"], capture_output=True).returncode == 0


@unittest.skipUnless(playwright_available(), 'node with playwright is required for the browser flow')
class SavedRunsBrowserTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()
        self.app = create_app({'DATABASE_URL': self.url, 'STATE_DIR': self.tmp.name,
                               'FIELD_CIPHER': make_cipher(), 'UPLOAD_USER': 'tester'})
        self.server = make_server('127.0.0.1', 0, self.app, threaded=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.app.extensions['parse_executor'].shutdown(wait=True)
        self.drop_db()

    def test_update_upload_lists_differences_then_sends_the_choice(self):
        with tempfile.NamedTemporaryFile(suffix='.pdf', dir=self.tmp.name, delete=False) as handle:
            handle.write(demo_pdf())
        result = subprocess.run(['node', str(ROOT/'tests/upload_update_browser.cjs'),
                                 f'http://127.0.0.1:{self.server.server_port}', handle.name],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_format_lab_import_try_record_enable_retire(self):
        from backend import parser_engine
        from backend.demo_pdf import demo_busplanner_pdf
        paths = []
        for name, data in (('a.pdf', demo_busplanner_pdf('SYN.001')), ('b.pdf', demo_busplanner_pdf('SYN.002'))):
            paths.append(Path(self.tmp.name, name))
            paths[-1].write_bytes(data)
        config = Path(self.tmp.name, 'config.yaml')
        config.write_text((parser_engine.BUILTIN_DIR / 'busplanner-run-directions.yaml').read_text(encoding='utf-8')
                          .replace('title: BusPlanner Run Directions Report', 'title: Browser test'), encoding='utf-8')
        result = subprocess.run(['node', str(ROOT/'tests/formats_browser.cjs'), f'http://127.0.0.1:{self.server.server_port}',
                                 str(config), *map(str, paths)], capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_route_check_row_says_why_a_leg_has_no_route(self):
        from backend.review import decide_point
        from backend.store import save_run, version_view
        from test_review_regressions import A, C, B, GATE, SCHOOL, move, stop
        maps = tempfile.TemporaryDirectory()
        self.addCleanup(maps.cleanup)
        nodes = [dict(type='node', id=i, lon=p[0], lat=p[1]) for i, p in ((1, A), (2, B), (3, C))]
        ways = [dict(type='way', id=10, nodes=[1, 2, 3], tags=dict(name='Example Road', highway='residential'))]
        Path(maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + ways)))
        os.environ['MAP_DATA_DIR'] = maps.name
        self.addCleanup(os.environ.pop, 'MAP_DATA_DIR', None)
        run = dict(run='SYN.900', description='PM SYNTHETIC', checks=dict(ok=True),
                   steps=[stop(1, 1, ''), move(2, 'Continue', 'EXAMPLE RD', 'SW', 200), stop(2, 3, '')],
                   stops=[dict(seq=i + 1, name=n, raw=n, time='2:25 PM', students=[]) for i, n in enumerate(['FIRST', 'SECOND'])])
        job = dict(owner='tester', sha256='0' * 64, size=1, result=dict(
            upload_context=dict(authority=dict(code='OSTA'), operator=dict(code='VOYAGO')),
            header=dict(route='V99'), runs=[run], generated=[], schema_version='test'))
        cipher = self.app.config['FIELD_CIPHER']
        version = save_run(self.engine, cipher, 'tester', 'job', 0, 'k', dict(body_group='BIG_YELLOW'), job)['version_id']
        for i, (where, key) in enumerate(((A, 'a'), (C, 'b'))):
            view = version_view(self.engine, 'tester', version)
            decide_point(self.engine, 'tester', version, view['run']['stops'][i]['point_id'],
                         view['version']['draft_revision'], key,
                         dict(action='CONFIRM', manual_position=dict(longitude=where[0], latitude=where[1])))
        from backend.recheck import run_once
        while run_once(self.engine, lambda: RoadMap(maps.name)):
            pass
        result = subprocess.run(['node', str(ROOT/'tests/segment_reason_browser.cjs'),
                                 f'http://127.0.0.1:{self.server.server_port}', version],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_save_reopen_and_lazy_students(self):
        with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as handle:
            handle.write(demo_pdf())
        try:
            result = subprocess.run(['node', str(ROOT/'tests/saved_runs_browser.cjs'),
                                     f'http://127.0.0.1:{self.server.server_port}', handle.name],
                                    capture_output=True, text=True, timeout=120)
        finally:
            os.unlink(handle.name)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def synthetic_review_version(self):
        """A saved Run with candidates on a synthetic road, and a recheck worker for it."""
        origin, step = (-75.7, 45.4), (0.000636 / math.cos(math.radians(45.4)), 0.000636)
        self.along = lambda m: [origin[0] + step[0] * m / 100, origin[1] + step[1] * m / 100]  # noqa: E731
        maps = tempfile.TemporaryDirectory()
        self.addCleanup(maps.cleanup)
        nodes = [dict(type='node', id=i + 1, lon=p[0], lat=p[1])
                 for i, p in enumerate(self.along(m) for m in (0, 100, 200))]
        Path(maps.name, 'osm-roads.json').write_text(json.dumps(dict(elements=nodes + [dict(
            type='way', id=10, nodes=[1, 2, 3], tags=dict(name='Example Road', highway='residential'))])))
        client = self.app.test_client()
        job = client.post('/api/uploads', data=dict(authority='OSTA', operator='VOYAGO', vehicle_body_group='BIG_YELLOW',
                                                    file=(io.BytesIO(demo_pdf()), 'x.pdf'))).get_json()
        for _ in range(200):
            if client.get('/api/jobs/' + job['job_id'], headers={'X-Job-Token': job['job_token']}).get_json().get('result'):
                break
            time.sleep(.05)
        version = client.post(f"/api/jobs/{job['job_id']}/runs/0/save", json={'body_group': 'BIG_YELLOW'},
                              headers={'X-Job-Token': job['job_token'], 'Idempotency-Key': 's'}).get_json()['version_id']
        engine = self.app.extensions['db']
        with write_tx(engine) as conn:
            points = [r.id for r in conn.execute(select(version_points.c.id).where(
                version_points.c.version_id == version).order_by(version_points.c.step_seq))]
            for point, metres in ((points[0], 0), (points[1], 100), (points[1], 160)):
                conn.execute(point_candidates.insert().values(
                    id=new_id(), version_id=version, point_id=point, lon=self.along(metres)[0],
                    lat=self.along(metres)[1], source_type='INTERSECTION', label=f'c{metres}', input_revision=1,
                    created_at=utcnow()))
        os.environ['MAP_DATA_DIR'] = maps.name
        self.addCleanup(os.environ.pop, 'MAP_DATA_DIR', None)
        stop = threading.Event()
        self.addCleanup(stop.set)
        threading.Thread(target=run_forever, args=(engine, lambda: RoadMap(maps.name), .2, stop),
                         daemon=True).start()
        return version, points

    def node(self, script, *args):
        result = subprocess.run(['node', str(ROOT/'tests'/script), f'http://127.0.0.1:{self.server.server_port}',
                                 *args], capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_point_review_candidates_basis_recheck_and_manual_placement(self):
        version, _ = self.synthetic_review_version()
        self.node('point_review_browser.cjs', version)

    def test_whole_route_approval_edit_and_library(self):
        from backend.review import decide_point
        from backend.db.schema import point_candidates
        version, points = self.synthetic_review_version()
        engine = self.app.extensions['db']
        client = self.app.test_client()
        revision = lambda: client.get(f'/api/versions/{version}').get_json()['version']['draft_revision']  # noqa: E731
        # Only the stop with two candidates needs a person; the other is left to the automatic check.
        with engine.connect() as conn:
            chosen = conn.execute(select(point_candidates.c.id).where(point_candidates.c.point_id == points[1],
                                                                      point_candidates.c.label == 'c100')).scalar()
        decide_point(engine, 'tester', version, points[1], revision(), 'k1', dict(action='CONFIRM', candidate_id=chosen))
        for _ in range(150):
            view = client.get(f'/api/versions/{version}').get_json()
            if [s['review']['state'] for s in view['run']['stops']] == ['AUTO_NORMAL', 'CONFIRMED'] and \
                    client.get(f'/api/versions/{version}/approval').get_json().get('ready'):
                break
            time.sleep(.1)
        self.assertEqual([s['review']['state'] for s in view['run']['stops']], ['AUTO_NORMAL', 'CONFIRMED'])
        self.node('approval_browser.cjs', version)
