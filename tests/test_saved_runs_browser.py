"""PR 2 browser flow: upload, save one Run, reopen it from the library, open a stop, change the vehicle."""
import os
import shutil
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path

from werkzeug.serving import make_server

from backend.app import create_app
from backend.demo_pdf import demo_pdf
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
