"""Upload, open a saved route, come back to the same upload (sessionStorage), synthetic data only."""
import os
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from werkzeug.serving import make_server

from backend.app import create_app
from backend.demo_pdf import demo_pdf
from storage_helpers import StorageCase, make_cipher
from test_saved_runs_browser import playwright_available

ROOT = Path(__file__).resolve().parents[1]


def under_prefix(app, prefix='/school-nav'):
    """Serve the app the way the proxy does: pages and assets live under /school-nav/."""
    def wsgi(environ, start_response):
        path = environ.get('PATH_INFO', '')
        if path.startswith(prefix):
            environ = dict(environ, PATH_INFO=path[len(prefix):] or '/')
        return app(environ, start_response)
    return wsgi


@unittest.skipUnless(playwright_available(), 'node with playwright is required for the browser flow')
class UploadReturnBrowserTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()
        self.app = create_app({'DATABASE_URL': self.url, 'STATE_DIR': self.tmp.name,
                               'FIELD_CIPHER': make_cipher(), 'UPLOAD_USER': 'tester'})
        self.server = make_server('127.0.0.1', 0, under_prefix(self.app), threaded=True)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.app.extensions['parse_executor'].shutdown(wait=True)
        self.drop_db()

    def test_back_to_this_upload_after_opening_a_route(self):
        with tempfile.NamedTemporaryFile(suffix='.pdf', dir=self.tmp.name, delete=False) as handle:
            handle.write(demo_pdf())
        result = subprocess.run(['node', str(ROOT/'tests/upload_return_browser.cjs'),
                                 f'http://127.0.0.1:{self.server.server_port}/school-nav', handle.name],
                                capture_output=True, text=True, timeout=180)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
