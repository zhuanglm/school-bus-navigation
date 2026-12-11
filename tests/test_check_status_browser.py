"""Route page check status: results read even when the check finished first; an unqueued check starts itself."""
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from sqlalchemy import delete, update
from werkzeug.serving import make_server

from backend.app import create_app
from backend.db import write_tx
from backend.db.schema import processing_jobs, version_points, version_segments
from backend.demo_pdf import demo_pdf
from backend.recheck import run_forever
from storage_helpers import StorageCase, make_cipher
from test_saved_runs_browser import playwright_available
from test_upload_return_browser import under_prefix

ROOT = Path(__file__).resolve().parents[1]


def no_map():
    raise FileNotFoundError('no map in this test: every leg fails visibly')


@unittest.skipUnless(playwright_available(), 'node with playwright is required for the browser flow')
class CheckStatusBrowserTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()
        self.app = create_app({'DATABASE_URL': self.url, 'STATE_DIR': self.tmp.name,
                               'FIELD_CIPHER': make_cipher(), 'UPLOAD_USER': 'tester'})
        self.server = make_server('127.0.0.1', 0, under_prefix(self.app), threaded=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.base = f'http://127.0.0.1:{self.server.server_port}/school-nav'
        self.stop = threading.Event()
        self.worker = threading.Thread(target=run_forever, args=(self.engine, no_map),
                                       kwargs=dict(poll_seconds=0.2, stop=self.stop), daemon=True)

    def tearDown(self):
        self.stop.set()
        if self.worker.is_alive():
            self.worker.join(5)
        self.server.shutdown()
        self.app.extensions['parse_executor'].shutdown(wait=True)
        self.drop_db()

    def node(self, phase, arg):
        result = subprocess.run(['node', str(ROOT/'tests/check_status_browser.cjs'), self.base, phase, arg],
                                capture_output=True, text=True, timeout=120)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout

    def drain(self):
        from backend.recheck import run_once
        while run_once(self.engine, no_map):
            pass

    def test_page_shows_results_or_starts_the_check(self):
        with tempfile.NamedTemporaryFile(suffix='.pdf', dir=self.tmp.name, delete=False) as handle:
            handle.write(demo_pdf())
        out = self.node('save', handle.name)
        version = next(line.split()[1] for line in out.splitlines() if line.startswith('VERSION'))
        self.drain()                       # the check finished before the page reads it again
        self.node('stale', version)
        self.node('error', version)
        with write_tx(self.engine) as conn:  # as if the check had never been queued
            conn.execute(delete(processing_jobs).where(processing_jobs.c.version_id == version))
            conn.execute(update(version_points).where(version_points.c.version_id == version)
                         .values(auto_state=None, auto_input_hash=None, auto_detail_json=None))
            conn.execute(update(version_segments).where(version_segments.c.version_id == version)
                         .values(check_state='NOT_CHECKED', input_hash=None))
        self.worker.start()
        self.node('unqueued', version)
