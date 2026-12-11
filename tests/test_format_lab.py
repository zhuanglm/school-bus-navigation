"""Format lab: import, trial, check, enable, roll back (docs/PARSER-PLUGINS.md 2.6-2.8, 4.2).

Synthetic PDFs only. Trials go through the real isolated worker.
"""
import io
import json
import time
import unittest

from sqlalchemy import select

from backend import parser_engine
from backend.app import create_app
from backend.db.schema import audit_log, parser_configs
from backend.demo_pdf import demo_busplanner_pdf, demo_pdf
from storage_helpers import StorageCase, make_cipher

BUSPLANNER = (parser_engine.BUILTIN_DIR / 'busplanner-run-directions.yaml').read_text(encoding='utf-8')


class FormatLabTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()
        self.app = create_app({'DATABASE_URL': self.url, 'STATE_DIR': self.tmp.name, 'FIELD_CIPHER': make_cipher(),
                               'UPLOAD_USER': 'tester', 'REAL_UPLOADS': False})
        self.client = self.app.test_client()

    def tearDown(self):
        self.app.extensions['parse_executor'].shutdown(wait=True)
        self.drop_db()

    def post(self, path, **kw):
        return self.client.post('/api/formats/' + path, **kw)

    def imported(self, text):
        r = self.post('import', json=dict(yaml=text))
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def trial(self, config_id, data):
        r = self.post(f'{config_id}/trials', data=dict(file=(io.BytesIO(data), 's.pdf')),
                      content_type='multipart/form-data')
        self.assertEqual(r.status_code, 200, r.get_json())
        return r.get_json()

    def confirm(self, config_id, trial, reason=None):
        return self.post(f'{config_id}/trials/{trial["trial_id"]}/confirm', json=dict(reason=reason))

    def version(self, format_id, config_id):
        f = next(f for f in self.client.get('/api/formats').get_json()['formats'] if f['format_id'] == format_id)
        return f, next((v for v in f['versions'] if v['id'] == config_id), None)

    def qualify(self, config_id):
        for run in ('SYN.001', 'SYN.002'):
            trial = self.trial(config_id, demo_busplanner_pdf(run))
            self.assertEqual(self.confirm(config_id, trial).status_code, 200)

    def upload_format(self, data):
        # The upload flow accepts only the Voyago demo in synthetic mode; parse the way the worker does.
        from backend.parser_worker import parse_preview
        import tempfile, os
        with tempfile.NamedTemporaryFile(suffix='.pdf', delete=False) as f:
            f.write(data)
        try:
            os.environ['SCHOOL_NAV_DATABASE_URL'] = self.url
            return parse_preview(f.name)['format']
        finally:
            os.environ.pop('SCHOOL_NAV_DATABASE_URL', None)
            os.unlink(f.name)

    def test_overview_lists_builtins_in_effect(self):
        formats = {f['format_id']: f for f in self.client.get('/api/formats').get_json()['formats']}
        self.assertEqual(set(formats), {'voyago-route-directions', 'voyago-route-directions-from-start',
                                        'busplanner-run-directions'})
        self.assertTrue(all(f['in_effect'] == 'builtin' for f in formats.values()))

    def test_import_checks_the_config_and_keeps_a_draft(self):
        r = self.post('import', json=dict(yaml=BUSPLANNER.replace('kind: move', 'kind: shell')))
        self.assertEqual(r.status_code, 400)
        self.assertEqual(r.get_json()['error'], 'config_invalid')
        self.assertIn('unknown kind', r.get_json()['detail'])
        first = self.imported(BUSPLANNER)
        self.assertEqual((first['version'], first['existing']), (1, False))
        self.assertEqual(self.imported(BUSPLANNER)['existing'], True)
        self.assertEqual(self.imported(BUSPLANNER.replace('title: BusPlanner', 'title: BP'))['version'], 2)
        _, v = self.version('busplanner-run-directions', first['id'])
        self.assertEqual(v['state'], 'DRAFT')
        export = self.client.get(f'/api/formats/{first["id"]}/yaml')
        self.assertEqual(export.get_data(as_text=True), BUSPLANNER)
        self.assertEqual(self.client.get('/api/formats/builtin:busplanner-run-directions/yaml').get_data(as_text=True),
                         BUSPLANNER)

    def test_trial_shows_counts_and_shapes_never_names(self):
        config = self.imported(BUSPLANNER.replace('title: BusPlanner Run Directions Report', 'title: edited'))
        trial = self.trial(config['id'], demo_busplanner_pdf())
        body = json.dumps(trial)
        for text in ('Example, Fictional', 'Sample, Person', 'Another, Example', 'FICTIONAL COMMENT'):
            self.assertNotIn(text, body)
        self.assertEqual(trial['result']['runs'][0]['comment_count'], 1)
        self.assertTrue(trial['detected'])
        self.assertEqual(trial['conflicts'], [])
        self.assertEqual(trial['compare']['changed'], 0)       # same rules as the built-in it would replace
        self.assertEqual(trial['summary']['run_count'], 1)
        self.assertTrue(trial['summary']['checks_ok'])
        self.assertEqual(trial['result']['runs'][0]['stops'][0]['student_summary']['met_at_bus']['SK'], 1)
        # A Voyago file is not recognised by this config.
        other = self.trial(config['id'], demo_pdf())
        self.assertFalse(other['detected'])
        self.assertEqual(other['conflicts'], ['voyago-route-directions'])
        self.assertEqual(self.confirm(config['id'], other).status_code, 409)

    def test_trial_lists_where_a_new_version_differs(self):
        changed = BUSPLANNER.replace("{regex: '^Comment \\d+ (?P<comment>.*)$', run: present, do: run, append_to: comments}",
                                     "{regex: '^Comment \\d+ (?P<comment>.*)$', do: skip}")
        self.assertNotEqual(changed, BUSPLANNER)
        config = self.imported(changed)
        trial = self.trial(config['id'], demo_busplanner_pdf())
        self.assertEqual(trial['compare']['paths'], ['runs[0].comments'])

    def test_enable_needs_two_checked_samples_then_uploads_use_it(self):
        config = self.imported(BUSPLANNER.replace('title: BusPlanner Run Directions Report', 'title: v1'))
        r = self.post(f'{config["id"]}/enable')
        self.assertEqual((r.status_code, r.get_json()['error']), (409, 'not_ready'))
        trial = self.trial(config['id'], demo_busplanner_pdf())
        self.assertEqual(self.confirm(config['id'], trial).get_json()['state'], 'DRAFT')
        # The same file twice is still one sample.
        self.assertEqual(self.confirm(config['id'], self.trial(config['id'], demo_busplanner_pdf())).get_json()['state'], 'DRAFT')
        self.assertEqual(self.post(f'{config["id"]}/enable').status_code, 409)
        trial = self.trial(config['id'], demo_busplanner_pdf('SYN.002'))
        self.assertEqual(self.confirm(config['id'], trial).get_json()['state'], 'TESTED')
        self.assertEqual(self.post(f'{config["id"]}/enable').get_json()['state'], 'ENABLED')
        f, v = self.version('busplanner-run-directions', config['id'])
        self.assertEqual((f['in_effect'], v['state'], v['effective']), ('table', 'ENABLED', True))
        fmt = self.upload_format(demo_busplanner_pdf())
        self.assertEqual((fmt['config_origin'], fmt['config_version']), ('table', 1))
        # Only hashes and counts are kept for a sample.
        with self.engine.connect() as conn:
            stored = conn.execute(select(parser_configs.c.validation_json)).scalar()
            actions = [r.action for r in conn.execute(select(audit_log.c.action)
                                                       .where(audit_log.c.object_type == 'parser_config'))]
        self.assertNotIn('Example', stored)
        self.assertNotIn('SAMPLE AVE', stored)
        self.assertIn('parser_config_enabled', actions)

    def test_new_version_replaces_rollback_and_retire(self):
        v1 = self.imported(BUSPLANNER.replace('title: BusPlanner Run Directions Report', 'title: v1'))
        self.qualify(v1['id'])
        self.post(f'{v1["id"]}/enable')
        v2 = self.imported(BUSPLANNER.replace('title: BusPlanner Run Directions Report', 'title: v2'))
        self.qualify(v2['id'])
        self.assertEqual(self.post(f'{v2["id"]}/enable').get_json()['replaced'], v1['id'])
        self.assertEqual(self.version('busplanner-run-directions', v1['id'])[1]['state'], 'RETIRED')
        # Roll back: the retired version keeps its checked samples and can be enabled again.
        self.assertEqual(self.post(f'{v1["id"]}/enable').get_json()['state'], 'ENABLED')
        self.assertEqual(self.version('busplanner-run-directions', v2['id'])[1]['state'], 'RETIRED')
        self.assertEqual(self.upload_format(demo_busplanner_pdf())['config_version'], 1)
        r = self.post(f'{v1["id"]}/retire').get_json()
        self.assertEqual((r['state'], r['builtin']), ('RETIRED', True))
        f, _ = self.version('busplanner-run-directions', v1['id'])
        self.assertEqual(f['in_effect'], 'builtin')
        self.assertEqual(self.upload_format(demo_busplanner_pdf())['config_origin'], 'builtin')

    def test_detection_that_claims_another_format_cannot_be_enabled(self):
        greedy = BUSPLANNER.replace('page1_contains: ["Run Directions Report", "Run:"]', 'page1_contains: ["Run:"]')
        config = self.imported(greedy)
        trial = self.trial(config['id'], demo_busplanner_pdf())
        # This sample is recognised by the greedy config only, so it can be recorded...
        self.assertEqual(trial['conflicts'], [])
        self.assertEqual(self.confirm(config['id'], trial).status_code, 200)
        self.assertEqual(self.confirm(config['id'], self.trial(config['id'], demo_busplanner_pdf('SYN.002'))).status_code, 200)
        # ...but enabling it would make the synthetic Voyago sample match two configs.
        r = self.post(f'{config["id"]}/enable')
        self.assertEqual((r.status_code, r.get_json()['error']), (409, 'detection_conflict'))
        self.assertEqual(r.get_json()['problems'][0]['sample'], 'voyago-route-directions')

    def test_failed_cross_checks_need_a_reason(self):
        broken = BUSPLANNER.replace("units: {m: 1, km: 1000}", "units: {m: 1, km: 100}")
        config = self.imported(broken)
        trial = self.trial(config['id'], demo_busplanner_pdf())
        self.assertFalse(trial['summary']['checks_ok'])
        r = self.confirm(config['id'], trial)
        self.assertEqual((r.status_code, r.get_json()['error']), (400, 'reason_required'))
        self.assertEqual(self.confirm(config['id'], trial, reason='synthetic test').status_code, 200)

    def test_only_format_admins(self):
        self.app.config['FORMAT_ADMINS'] = ['someone-else']
        self.assertEqual(self.client.get('/api/formats').status_code, 403)
        self.assertEqual(self.post('import', json=dict(yaml=BUSPLANNER)).status_code, 403)

    def test_trial_expires_and_belongs_to_its_config(self):
        a = self.imported(BUSPLANNER.replace('title: BusPlanner Run Directions Report', 'title: a'))
        b = self.imported(BUSPLANNER.replace('title: BusPlanner Run Directions Report', 'title: b'))
        trial = self.trial(a['id'], demo_busplanner_pdf())
        self.assertEqual(self.confirm(b['id'], trial).status_code, 410)
        self.app.config['JOB_TTL'] = 0
        time.sleep(0.01)
        self.assertEqual(self.confirm(a['id'], trial).status_code, 410)


if __name__ == '__main__':
    unittest.main()
