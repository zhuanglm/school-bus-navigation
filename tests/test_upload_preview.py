import io
import time
import unittest
from unittest.mock import patch

from backend.app import create_app
from backend.demo_pdf import demo_pdf

FIELDS={'authority':'OSTA','operator':'VOYAGO','vehicle_body_group':'MINIBUS','wheelchair_accessible':'true'}


class UploadTests(unittest.TestCase):
    def setUp(self):
        self.app=create_app({'TESTING':True})
        self.client=self.app.test_client()

    def tearDown(self):
        self.app.extensions['parse_executor'].shutdown(wait=True)

    def upload(self,content,**fields):
        return self.client.post('/api/uploads',data=dict(FIELDS,**fields,file=(io.BytesIO(content),'sample.pdf')))

    def wait(self,job):
        for _ in range(100):
            response=self.client.get('/api/jobs/'+job['job_id'],headers={'X-Job-Token':job['job_token']})
            data=response.get_json()
            if data.get('result'):
                return data
            time.sleep(.05)
        self.fail('worker did not complete')

    def test_actual_upload_child_parser_and_two_run_preview(self):
        sample=self.client.get('/api/demo.pdf').data
        self.assertEqual(sample,demo_pdf())
        response=self.upload(sample)
        self.assertEqual(response.status_code,202)
        job=response.get_json()
        self.assertEqual(self.client.get('/api/jobs/'+job['job_id']).status_code,404)
        result=self.wait(job)
        self.assertEqual(result['status'],'needs_review')
        self.assertFalse(result['result']['navigation_ready'])
        self.assertEqual(len(result['result']['runs']),2)
        for run in result['result']['runs']:
            self.assertEqual(len(run['stops']),2)
            self.assertTrue(run['checks']['ok'])
            self.assertEqual([s['step_seq'] for s in run['steps']],list(range(1,6)))
            self.assertEqual(run['steps'][2]['between_stops'],[1,2])
            self.assertEqual(run['vehicle'],dict(body_group='MINIBUS',wheelchair_accessible=True,source='upload_default',pdf_body_group=None))
        self.assertEqual(result['result']['upload_context']['authority']['code'],'OSTA')
        self.assertEqual(result['result']['upload_context']['operator_check'],'match')

    def test_upload_preview_builds_maps_in_a_second_step_through_the_shared_pipeline(self):
        import json,os,tempfile
        from pathlib import Path
        maps=tempfile.TemporaryDirectory();self.addCleanup(maps.cleanup)
        nodes=[dict(type='node',id=1,lon=-75.7,lat=45.4),dict(type='node',id=2,lon=-75.699,lat=45.4)]
        ways=[dict(type='way',id=10,nodes=[1,2],tags=dict(name='Unrelated Road',highway='residential'))]
        Path(maps.name,'osm-roads.json').write_text(json.dumps(dict(elements=nodes+ways)))
        calls=[]
        real=__import__('subprocess').run
        def spy(args,**kw):
            calls.append([a for a in args if a.startswith('--')])
            return real(args,**kw)
        with patch.dict(os.environ,MAP_DATA_DIR=maps.name),patch('backend.app.subprocess.run',side_effect=spy):
            result=self.wait(self.upload(self.client.get('/api/demo.pdf').data).get_json())
        self.assertEqual(calls,[['--parse-only'],['--map']])   # isolated parse, then the shared route pipeline
        self.assertNotIn('map_error',result['result'])
        for run in result['result']['runs']:
            self.assertIn('segments',run['map'])

    def test_vehicle_and_organization_are_validated_before_parsing(self):
        with patch('backend.app.subprocess.run') as worker:
            for fields,error in [({'vehicle_body_group':''},'vehicle_body_group_required'),
                                 ({'vehicle_body_group':'WHEELCHAIR'},'vehicle_body_group_required'),
                                 ({'wheelchair_accessible':'maybe'},'invalid_wheelchair'),
                                 ({'authority':'XYZ'},'organization_required'),
                                 ({'operator':'OTHER'},'organization_required')]:
                response=self.upload(demo_pdf(),**fields)
                self.assertEqual(response.status_code,400,fields)
                self.assertEqual(response.get_json()['error'],error)
            worker.assert_not_called()

    def test_context_lists_platform_organizations(self):
        data=self.client.get('/api/context').get_json()
        self.assertEqual(data['authorities'][0]['code'],'OSTA')
        self.assertEqual(data['vehicle_body_groups'],['MINIVAN','MINIBUS','BIG_YELLOW','UNKNOWN'])

    def test_other_operator_route_book_is_rejected(self):
        app=create_app({'TESTING':True,'ORG_CONTEXT':{'authorities':[{'code':'OSTA','name':'Ottawa Student Transportation Authority'}],
                        'operators':[{'code':'OTHER','name':'Other Bus Co','aliases':[],'authorities':['OSTA']}]}})
        client=app.test_client()
        try:
            job=client.post('/api/uploads',data=dict(FIELDS,operator='OTHER',file=(io.BytesIO(demo_pdf()),'x.pdf'))).get_json()
            for _ in range(100):
                data=client.get('/api/jobs/'+job['job_id'],headers={'X-Job-Token':job['job_token']}).get_json()
                if data.get('result'):break
                time.sleep(.05)
            self.assertEqual(data['result'],{'status':'failed','error':'operator_mismatch'})
        finally:
            app.extensions['parse_executor'].shutdown(wait=True)

    def test_non_demo_pdf_rejected_before_parsing(self):
        with patch('backend.app.subprocess.run') as worker:
            response=self.upload(b'%PDF-1.7\nnot-the-exact-demo')
            self.assertEqual(response.status_code,403)
            self.assertEqual(response.get_json()['error'],'synthetic_only')
            worker.assert_not_called()

    def test_invalid_missing_and_oversized_files(self):
        self.assertEqual(self.client.post('/api/uploads').status_code,400)
        self.assertEqual(self.upload(b'not a pdf').status_code,415)
        self.assertEqual(self.upload(b'%PDF-'+b'x'*(5*1024*1024)).status_code,413)

    def test_timeout_is_a_sanitized_failure(self):
        import subprocess
        with patch('backend.app.subprocess.run',side_effect=subprocess.TimeoutExpired('private-path',30)):
            job=self.upload(demo_pdf()).get_json()
            result=self.wait(job)
        self.assertEqual(result['result']['error'],'parse_timeout')
        self.assertNotIn('private-path',str(result))

    def test_real_mode_requires_tls_auth_and_accepts_non_demo(self):
        import base64
        password = 'test-password-for-real-mode-only'
        app = create_app({'TESTING': True, 'REAL_UPLOADS': True, 'UPLOAD_PASSWORD': password})
        client = app.test_client()
        headers = {'X-Forwarded-Proto': 'https', 'Authorization': 'Basic ' + base64.b64encode(('raymond:'+password).encode()).decode()}
        try:
            self.assertEqual(client.get('/api/health').status_code, 403)
            self.assertEqual(client.get('/api/health', headers={'X-Forwarded-Proto':'https'}).status_code, 401)
            self.assertTrue(client.get('/api/health', headers=headers).get_json()['real_uploads_enabled'])
            self.assertEqual(client.get('/api/demo.pdf', headers=headers).status_code, 404)
            with patch('backend.app.subprocess.run') as worker:
                worker.return_value.returncode = 0
                worker.return_value.stdout = b'{"status":"failed","error":"unsupported_format"}'
                response = client.post('/api/uploads', headers=headers, data=dict(FIELDS,file=(io.BytesIO(b'%PDF-non-demo'),'route.pdf')))
                self.assertEqual(response.status_code, 202)
        finally:
            app.extensions['parse_executor'].shutdown(wait=True)

    def test_login_form_and_remembered_session(self):
        import re
        app=create_app({'TESTING':True,'REAL_UPLOADS':True,'UPLOAD_PASSWORD':'test-password-for-real-mode-only'})
        client=app.test_client()
        try:
            response=client.get('/login',base_url='https://example.test')
            self.assertIn(b'autocomplete="current-password"',response.data)
            csrf=re.search(rb'name="csrf" value="([^"]+)"',response.data).group(1).decode()
            response=client.post('/login',base_url='https://example.test',data={'csrf':csrf,'username':'raymond','password':'test-password-for-real-mode-only','remember':'yes'})
            self.assertEqual(response.status_code,303)
            self.assertIn('Secure',response.headers['Set-Cookie'])
            self.assertIn('HttpOnly',response.headers['Set-Cookie'])
            self.assertEqual(client.get('/api/health',base_url='https://example.test').status_code,200)
            self.assertEqual(client.post('/api/uploads',base_url='https://example.test').status_code,403)
            self.assertEqual(client.post('/api/logout',base_url='https://example.test',headers={'Origin':'https://example.test'}).status_code,200)
            self.assertEqual(client.get('/api/health',base_url='https://example.test').status_code,401)
        finally:
            app.extensions['parse_executor'].shutdown(wait=True)

    def test_queue_limit(self):
        app=create_app({'TESTING':True,'MAX_JOBS':0})
        try:
            self.assertEqual(app.test_client().post('/api/uploads',data=dict(FIELDS,file=(io.BytesIO(demo_pdf()),'x.pdf'))).status_code,429)
        finally:
            app.extensions['parse_executor'].shutdown()


if __name__=='__main__':
    unittest.main()
