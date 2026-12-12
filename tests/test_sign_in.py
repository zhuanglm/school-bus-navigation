"""Google sign-in, first sign-in registration and sessions (ARCHITECTURE 8.4) against a mock Google."""
import base64
import io
import json
import re
import threading
import time
from unittest.mock import patch
from urllib.parse import parse_qs, urlparse
import unittest

from cryptography.hazmat.primitives.asymmetric import rsa
import jwt
from sqlalchemy import func, select, update

from backend import auth
from backend.app import create_app
from backend.db.schema import oidc_login_states, org_memberships, user_identities, user_sessions, users
from backend.db.seed import seed
from storage_helpers import StorageCase, make_cipher

BASE = 'https://example.test/school-nav'
ORIGIN = {'Origin': 'https://example.test'}
FIELDS = {'authority': 'OSTA', 'operator': 'VOYAGO', 'vehicle_body_group': 'MINIBUS', 'wheelchair_accessible': 'true'}
CLIENT_ID = 'client-123.apps.googleusercontent.com'
PASSWORD = 'test-password-for-real-mode-only'
ORG = {'authorities': [{'code': 'OSTA', 'name': 'Test Authority'}],
       'operators': [{'code': 'VOYAGO', 'name': 'Voyago', 'aliases': ['VOYAGO'], 'authorities': ['OSTA']},
                     {'code': 'OTHERCO', 'name': 'Other Co', 'aliases': ['OTHERCO'], 'authorities': ['OSTA']}]}


class FakeGoogle:
    """Discovery, JWKS and a token endpoint that hands back the next prepared ID token."""

    def __init__(self):
        self.key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        self.kid = 'k1'
        self.claims = {}
        self.overrides = {}
        self.sign_with = None
        self.token_error = False
        self.exchanges = []

    def jwk(self):
        data = jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key(), as_dict=True)
        return dict(data, kid=self.kid, alg='RS256', use='sig')

    def get_json(self, url):
        if url == auth.GOOGLE_DISCOVERY:
            return {'issuer': 'https://accounts.google.com',
                    'authorization_endpoint': 'https://accounts.google.test/o/oauth2/v2/auth',
                    'token_endpoint': 'https://oauth2.google.test/token',
                    'jwks_uri': 'https://www.google.test/oauth2/v3/certs'}
        if url == 'https://www.google.test/oauth2/v3/certs':
            return {'keys': [self.jwk()]}
        raise AssertionError(url)

    def post_form(self, url, data):
        self.exchanges.append(data)
        if self.token_error:
            raise auth.SignInError('token_exchange_failed')
        now = int(time.time())
        claims = dict(iss='https://accounts.google.com', aud=CLIENT_ID, iat=now, exp=now + 300,
                      nonce=self.claims.pop('nonce'), **self.claims)
        claims.update(self.overrides)
        claims = {k: v for k, v in claims.items() if v is not None}
        key = self.sign_with or self.key
        return {'id_token': jwt.encode(claims, key, algorithm='RS256', headers={'kid': self.kid})}


class SignInTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()
        seed(self.engine, ORG, 'raymond')
        self.google = FakeGoogle()
        self.apps = []
        self.app = self.new_app()
        self.client = self.app.test_client()

    def new_app(self, **config):
        app = create_app(dict({'TESTING': True, 'REAL_UPLOADS': True, 'UPLOAD_PASSWORD': PASSWORD,
                               'DATABASE_URL': self.url, 'STATE_DIR': self.tmp.name,
                               'FIELD_CIPHER': make_cipher(), 'ORG_CONTEXT': ORG,
                               'GOOGLE_CLIENT_ID': CLIENT_ID, 'GOOGLE_CLIENT_SECRET': 'secret',
                               'PUBLIC_BASE_URL': 'https://example.test/school-nav', 'OIDC_HTTP': self.google},
                              **config))
        self.apps.append(app)
        return app

    def tearDown(self):
        for app in self.apps:
            app.extensions['parse_executor'].shutdown(wait=True)
        self.drop_db()

    # --- helpers ---

    def get(self, path, client=None, **kw):
        return (client or self.client).get(path, base_url=BASE, **kw)

    def post(self, path, client=None, **kw):
        return (client or self.client).post(path, base_url=BASE, **kw)

    def start(self, client=None):
        response = self.get('/auth/google/start', client)
        self.assertEqual(response.status_code, 303)
        query = parse_qs(urlparse(response.headers['Location']).query)
        return query

    def google_round(self, sub='sub-1', email='a@example.com', name='Ann', client=None, **overrides):
        """Start, let Google answer with these claims, and return the callback response."""
        query = self.start(client)
        self.assertEqual(query['code_challenge_method'], ['S256'])
        self.assertEqual(query['redirect_uri'], ['https://example.test/school-nav/auth/google/callback'])
        self.google.claims = dict(sub=sub, email=email, name=name, nonce=query['nonce'][0])
        self.google.overrides = overrides
        return self.get('/auth/google/callback?state=%s&code=c' % query['state'][0], client)

    def companies(self, client=None, token=None):
        page = self.get('/register?t=' + token, client)
        self.assertEqual(page.status_code, 200, page.data)
        csrf = re.search(rb'name="csrf" value="([^"]+)"', page.data).group(1).decode()
        options = dict((label.decode(), value.decode()) for value, label in
                       re.findall(rb'<option value="([^"]+)">([^<]+)</option>', page.data))
        return csrf, options

    def register(self, sub='sub-1', company='Test Authority · Voyago', client=None, **claims):
        response = self.google_round(sub=sub, client=client, **claims)
        self.assertEqual(response.status_code, 303, response.data)
        token = parse_qs(urlparse(response.headers['Location']).query)['t'][0]
        csrf, options = self.companies(client, token)
        response = self.post('/register', client, data={'csrf': csrf, 't': token, 'company': options[company]})
        self.assertEqual(response.status_code, 303, response.data)
        self.assertEqual(response.headers['Location'], '/school-nav/runs')
        return response

    def count(self, table):
        with self.engine.connect() as conn:
            return conn.execute(select(func.count()).select_from(table)).scalar()

    def login_of(self, sub):
        with self.engine.connect() as conn:
            return conn.execute(select(users.c.login).join(user_identities, user_identities.c.user_id == users.c.id)
                                .where(user_identities.c.subject == sub)).scalar()

    # --- registration and login ---

    def test_first_sign_in_registers_user_identity_and_membership_then_starts_session(self):
        users_before = self.count(users)
        self.assertEqual(self.get('/api/context').status_code, 401)
        response = self.google_round()
        self.assertTrue(response.headers['Location'].startswith('/school-nav/register?t='))
        # No account exists until the company is chosen.
        self.assertEqual(self.count(users), users_before)
        self.assertEqual(self.count(user_sessions), 0)
        self.assertEqual(self.get('/api/context').status_code, 401)
        token = parse_qs(urlparse(response.headers['Location']).query)['t'][0]
        csrf, options = self.companies(token=token)
        self.assertEqual(set(options), {'Test Authority · Voyago', 'Test Authority · Other Co'})
        bad = self.post('/register', data={'csrf': csrf, 't': token, 'company': ''})
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(self.count(users), users_before)
        response = self.post('/register', data={'csrf': csrf, 't': token, 'company': options['Test Authority · Voyago']})
        self.assertEqual(response.status_code, 303)
        cookie = response.headers.getlist('Set-Cookie')
        sid = next(c for c in cookie if c.startswith(auth.SESSION_COOKIE + '='))
        for flag in ('Secure', 'HttpOnly', 'SameSite=Lax', 'Path=/school-nav/'):
            self.assertIn(flag, sid)
        self.assertEqual(self.count(users), users_before + 1)
        self.assertEqual(self.count(user_identities), 1)
        with self.engine.connect() as conn:
            identity = conn.execute(select(user_identities)).first()
            self.assertEqual((identity.provider, identity.subject, identity.email), ('google', 'sub-1', 'a@example.com'))
            self.assertEqual(conn.execute(select(func.count()).select_from(org_memberships)
                                          .where(org_memberships.c.user_id == identity.user_id)).scalar(), 1)
            stored = conn.execute(select(user_sessions.c.token_hash)).scalar()
        self.assertNotIn(stored, sid)   # only the hash is stored
        context = self.get('/api/context').get_json()
        self.assertEqual([o['code'] for o in context['operators']], ['VOYAGO'])
        # The used registration page cannot be submitted again into another account.
        again = self.post('/register', data={'csrf': csrf, 't': token, 'company': options['Test Authority · Other Co']})
        self.assertEqual(again.status_code, 400)
        self.assertEqual(self.count(users), users_before + 1)

    def test_returning_user_maps_by_sub_and_email_is_display_only(self):
        self.register()
        first = self.login_of('sub-1')
        fresh = self.app.test_client()
        response = self.google_round(email='changed@example.com', name='Ann B', client=fresh)
        self.assertEqual((response.status_code, response.headers['Location']), (303, '/school-nav/runs'))
        self.assertEqual(self.login_of('sub-1'), first)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(select(user_identities.c.email)).scalar(), 'changed@example.com')
        # No e-mail at all still signs in the same user.
        response = self.google_round(email=None, name=None, client=self.app.test_client())
        self.assertEqual(response.headers['Location'], '/school-nav/runs')
        self.assertEqual(self.count(user_identities), 1)

    def test_another_sub_with_the_same_email_is_another_user(self):
        self.register()
        response = self.google_round(sub='sub-2', client=self.app.test_client())
        self.assertTrue(response.headers['Location'].startswith('/school-nav/register?t='))
        self.register(sub='sub-2', client=self.app.test_client())
        self.assertNotEqual(self.login_of('sub-1'), self.login_of('sub-2'))

    def test_double_register_submit_creates_one_user(self):
        response = self.google_round()
        token = parse_qs(urlparse(response.headers['Location']).query)['t'][0]
        csrf, options = self.companies(token=token)
        form = {'csrf': csrf, 't': token, 'company': options['Test Authority · Voyago']}
        # Two pending registrations for the same identity (two tabs) racing: one account wins.
        second = self.app.test_client()
        response2 = self.google_round(client=second)
        token2 = parse_qs(urlparse(response2.headers['Location']).query)['t'][0]
        csrf2, _ = self.companies(second, token2)
        results = []
        threads = [threading.Thread(target=lambda: results.append(self.post('/register', data=form).status_code)),
                   threading.Thread(target=lambda: results.append(self.post(
                       '/register', second, data={'csrf': csrf2, 't': token2,
                                                  'company': options['Test Authority · Other Co']}).status_code))]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(results, [303, 303])
        self.assertEqual(self.count(user_identities), 1)
        with self.engine.connect() as conn:
            user = conn.execute(select(user_identities.c.user_id)).scalar()
            self.assertEqual(conn.execute(select(func.count()).select_from(org_memberships)
                                          .where(org_memberships.c.user_id == user)).scalar(), 1)

    def test_cancel_and_token_exchange_failure_create_nothing(self):
        query = self.start()
        response = self.get('/auth/google/callback?state=%s&error=access_denied' % query['state'][0])
        self.assertEqual(response.status_code, 400)
        self.assertIn('已取消 Google 登录'.encode(), response.data)
        self.google.token_error = True
        query = self.start()
        response = self.get('/auth/google/callback?state=%s&code=c' % query['state'][0])
        self.assertEqual(response.status_code, 400)
        self.assertEqual((self.count(user_identities), self.count(user_sessions)), (0, 0))

    def test_state_is_one_time_browser_bound_and_expires(self):
        query = self.start()
        self.google.claims = dict(sub='sub-1', nonce=query['nonce'][0])
        callback = '/auth/google/callback?state=%s&code=c' % query['state'][0]
        # Another browser (no or another binding cookie) cannot complete it.
        self.assertEqual(self.get(callback, self.app.test_client()).status_code, 400)
        self.assertEqual(self.get('/auth/google/callback?state=forged&code=c').status_code, 400)
        self.assertEqual(self.get(callback).status_code, 303)
        self.assertEqual(self.get(callback).status_code, 400)   # replay
        state, browser, _, _ = auth.start_attempt(self.engine)
        auth.consume_attempt(self.engine, 'LOGIN', state, browser)
        with self.assertRaises(auth.SignInError) as used:
            auth.consume_attempt(self.engine, 'LOGIN', state, browser)
        self.assertEqual(used.exception.code, 'state_used')
        query = self.start()
        with self.engine.begin() as conn:
            conn.execute(update(oidc_login_states).values(expires_at='2000-01-01T00:00:00Z'))
        expired = self.get('/auth/google/callback?state=%s&code=c' % query['state'][0])
        self.assertEqual(expired.status_code, 400)
        self.assertIn('超时'.encode(), expired.data)
        self.assertEqual(len(self.google.exchanges), 1)   # rejected states never reach Google

    def test_id_token_checks(self):
        other_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        cases = [dict(iss='https://evil.example'), dict(aud='someone-else'), dict(nonce='wrong'),
                 dict(exp=int(time.time()) - 3600, iat=int(time.time()) - 7200), dict(sub=None)]
        for override in cases:
            with self.subTest(override=override):
                response = self.google_round(client=self.app.test_client(), **override)
                self.assertEqual(response.status_code, 400)
        self.google.sign_with = other_key
        self.assertEqual(self.google_round(client=self.app.test_client()).status_code, 400)
        self.assertEqual((self.count(user_identities), self.count(user_sessions)), (0, 0))
        self.assertEqual(self.count(oidc_login_states.select().where(
            oidc_login_states.c.purpose == 'REGISTER').subquery()), 0)

    def test_logout_revokes_and_sessions_expire(self):
        self.register()
        self.assertEqual(self.get('/api/context').status_code, 200)
        self.assertEqual(self.post('/api/logout', headers=ORIGIN).status_code, 200)
        with self.engine.connect() as conn:
            self.assertIsNotNone(conn.execute(select(user_sessions.c.revoked_at)).scalar())
        self.assertEqual(self.get('/api/context').status_code, 401)
        other = self.app.test_client()
        self.google_round(client=other)
        self.assertEqual(self.get('/api/context', other).status_code, 200)
        with self.engine.begin() as conn:
            conn.execute(update(user_sessions).values(expires_at='2000-01-01T00:00:00Z'))
        self.assertEqual(self.get('/api/context', other).status_code, 401)
        self.assertEqual(self.get('/upload', other).status_code, 302)

    def test_writes_need_same_origin(self):
        self.register()
        self.assertEqual(self.post('/api/uploads').status_code, 403)
        self.assertEqual(self.post('/api/uploads', headers={'Origin': 'https://evil.example'}).status_code, 403)

    # --- what a new user can reach ---

    def test_new_user_sees_only_own_data_and_company(self):
        self.make_version(self.make_trip())   # another user's draft
        self.register()
        self.assertEqual(self.get('/api/library').get_json()['runs'], [])
        self.assertEqual(self.get('/api/formats').status_code, 403)
        context = self.get('/api/context').get_json()
        self.assertEqual([o['code'] for o in context['operators']], ['VOYAGO'])
        self.assertEqual(context['default_operator'], 'VOYAGO')
        response = self.post('/api/uploads', headers=ORIGIN, data=dict(
            FIELDS, operator='OTHERCO', file=(io.BytesIO(b'%PDF-x'), 'x.pdf')))
        self.assertEqual((response.status_code, response.get_json()['error']), (400, 'organization_required'))

    def test_format_admin_by_login_or_user_id_never_email(self):
        self.register()
        with self.engine.connect() as conn:
            user = conn.execute(select(user_identities.c.user_id)).scalar()
        for admins, status in ((['a@example.com'], 403), ([user], 200)):
            app = self.new_app(FORMAT_ADMINS=admins)
            client = app.test_client()
            self.google_round(client=client)
            self.assertEqual(self.get('/api/formats', client).status_code, status)

    def test_job_belongs_to_its_uploader(self):
        self.register()
        with patch('backend.app.subprocess.run') as worker:
            worker.return_value.returncode = 0
            worker.return_value.stdout = b'{"status":"failed","error":"unsupported_format"}'
            response = self.post('/api/uploads', headers=ORIGIN,
                                 data=dict(FIELDS, file=(io.BytesIO(b'%PDF-x'), 'x.pdf')))
            self.assertEqual(response.status_code, 202)
            job = response.get_json()
            self.app.extensions['parse_executor'].shutdown(wait=True)
        path, headers = '/api/jobs/' + job['job_id'], {'X-Job-Token': job['job_token']}
        self.assertEqual(self.get(path, headers=headers).status_code, 200)
        admin = dict(headers, Authorization='Basic ' + base64.b64encode(('raymond:' + PASSWORD).encode()).decode())
        self.assertEqual(self.get(path, self.app.test_client(), headers=admin).status_code, 404)

    # --- the temporary admin account ---

    def test_format_navigation_is_hidden_for_google_user_and_unique_for_admin(self):
        self.register()
        self.assertNotIn(b'id="formats-link"', self.get('/upload').data)
        self.assertNotIn(b'id="formats-link"', self.get('/upload/desktop').data)
        self.assertEqual(self.get('/formats').status_code, 403)
        self.assertEqual(self.get('/api/formats').status_code, 403)
        admin = self.app.test_client()
        page = self.get('/login', admin)
        csrf = re.search(rb'name="csrf" value="([^"]+)"', page.data).group(1).decode()
        self.assertEqual(self.post('/login', admin, data={'csrf': csrf, 'username': 'raymond',
                                                       'password': PASSWORD}).status_code, 303)
        self.assertEqual(self.get('/upload/desktop', admin).data.count(b'id="formats-link"'), 1)
        self.assertNotIn(b'id="formats-link"', self.get('/upload?ui=mobile', admin).data)  # mobile driver flow: no format admin
        self.assertEqual(self.get('/formats', admin).status_code, 200)

    def test_canonical_pages_and_legacy_links(self):
        for old, new in (('/upload/login', 'login'), ('/upload/register?t=abc', 'register?t=abc'),
                         ('/upload/', 'upload'), ('/upload/library', 'runs'),
                         ('/upload/version?id=v1', 'version?id=v1'), ('/library', 'runs'),
                         ('/upload/style.css', 'assets/style.css')):
            with self.subTest(old=old):
                r = self.get(old)
                self.assertEqual(r.status_code, 307)
                self.assertEqual(r.headers['Location'], '/school-nav/' + new)
        self.assertEqual(self.post('/upload/login').status_code, 307)
        self.assertEqual(self.get('/upload/https://evil.test').status_code, 404)
        self.assertEqual(self.get('/runs').headers['Location'], '/school-nav/login')
        self.assertEqual(self.get('/upload/desktop').headers['Location'], '/school-nav/login')
        self.assertEqual(self.get('/assets/style.css').status_code, 200)
        login = self.get('/login').data
        self.assertIn(b'/school-nav/auth/google/start', login)
        self.assertIn(b'action="/school-nav/login"', login)
        self.register()
        for path in ('/runs', '/upload', '/upload/desktop'):
            self.assertEqual(self.get(path).status_code, 200)
        self.assertIn(b'href="/school-nav/runs"', self.get('/upload').data)
        self.assertIn(b'/school-nav/assets/app.js', self.get('/upload/desktop').data)
        self.assertEqual(self.get('/assets/library-desktop.js').status_code, 200)

    def test_desktop_and_mobile_pages_live_side_by_side(self):
        self.register()
        phone = {'User-Agent': 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) Mobile/15E148 Safari/604.1'}
        pc = {'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) Chrome/131.0 Safari/537.36'}
        # By device: phones get the app pages, computers the desktop pages, at the same addresses.
        self.assertIn(b'upload.js', self.get('/upload', headers=phone).data)
        self.assertIn(b'library.js?', self.get('/runs', headers=phone).data)
        self.assertIn(b'app.js', self.get('/upload', headers=pc).data)
        self.assertIn(b'library-desktop.js', self.get('/runs', headers=pc).data)
        self.assertIn(b'library.js?', self.get('/runs?source=pwa', headers=pc).data)  # the installed app
        self.assertEqual(self.get('/runs', headers=pc).headers['Vary'], 'Cookie, User-Agent')
        # An explicit choice is remembered for both pages until switched back.
        r = self.get('/runs?ui=desktop', headers=phone)
        self.assertIn(b'library-desktop.js', r.data)
        self.assertIn('school_nav_ui=desktop', r.headers['Set-Cookie'])
        self.assertIn(b'app.js', self.get('/upload', headers=phone).data)
        self.assertIn(b'id="mobile-link"', self.get('/upload', headers=phone).data)
        self.assertIn(b'library.js?', self.get('/runs?ui=mobile', headers=phone).data)
        self.assertIn(b'upload.js', self.get('/upload', headers=phone).data)
        self.assertIn(b'upload.js', self.get('/upload', headers=pc).data)
        self.assertEqual(self.get('/assets/upload.js').status_code, 200)

    def test_preexisting_legacy_google_callback_uses_original_redirect_uri(self):
        q = self.start()
        self.google.claims = dict(sub='legacy-sub', nonce=q['nonce'][0])
        r = self.get('/upload/auth/google/callback?state=%s&code=legacy' % q['state'][0])
        self.assertEqual(r.status_code, 303)
        self.assertTrue(r.headers['Location'].startswith('/school-nav/register?t='))
        self.assertEqual(self.google.exchanges[-1]['redirect_uri'],
                         'https://example.test/school-nav/upload/auth/google/callback')

    def test_admin_password_login_still_works(self):
        page = self.get('/login')
        self.assertIn(b'google-login', page.data)
        self.assertIn(b'admin-login', page.data)
        csrf = re.search(rb'name="csrf" value="([^"]+)"', page.data).group(1).decode()
        wrong = self.post('/login', data={'csrf': csrf, 'username': 'raymond', 'password': 'nope'})
        self.assertEqual(wrong.status_code, 401)
        response = self.post('/login', data={'csrf': csrf, 'username': 'raymond', 'password': PASSWORD})
        self.assertEqual(response.status_code, 303)
        with self.engine.connect() as conn:
            self.assertEqual(conn.execute(select(user_sessions.c.method)).scalar(), 'password')
        context = self.get('/api/context').get_json()
        self.assertEqual({o['code'] for o in context['operators']}, {'VOYAGO', 'OTHERCO'})
        self.assertEqual(self.get('/api/formats').status_code, 200)
        basic = {'Authorization': 'Basic ' + base64.b64encode(('raymond:' + PASSWORD).encode()).decode()}
        self.assertEqual(self.get('/api/context', self.app.test_client(), headers=basic).status_code, 200)

    def test_disabled_admin_is_refused_on_every_path(self):
        page = self.get('/login')
        csrf = re.search(rb'name="csrf" value="([^"]+)"', page.data).group(1).decode()
        self.assertEqual(self.post('/login', data={'csrf': csrf, 'username': 'raymond', 'password': PASSWORD})
                         .status_code, 303)
        with self.engine.begin() as conn:
            conn.execute(update(users).where(users.c.login == 'raymond').values(status='DISABLED'))
        basic = {'Authorization': 'Basic ' + base64.b64encode(('raymond:' + PASSWORD).encode()).decode()}
        fresh = self.app.test_client()
        for path in ('/api/formats', '/api/context', '/api/library'):
            with self.subTest(path=path):
                self.assertEqual(self.get(path, fresh, headers=basic).status_code, 403)
                self.assertEqual(self.get(path).status_code, 401)   # the earlier session ends too
        page = self.get('/login', fresh)
        csrf = re.search(rb'name="csrf" value="([^"]+)"', page.data).group(1).decode()
        response = self.post('/login', fresh, data={'csrf': csrf, 'username': 'raymond', 'password': PASSWORD})
        self.assertEqual(response.status_code, 403)

    def test_password_login_can_be_turned_off(self):
        app = self.new_app(PASSWORD_LOGIN=False)
        client = app.test_client()
        page = self.get('/login', client)
        self.assertNotIn(b'admin-login', page.data)
        csrf = re.search(rb'name="csrf" value="([^"]+)"', page.data)
        response = self.post('/login', client, data={'csrf': csrf.group(1).decode() if csrf else '',
                                                     'username': 'raymond', 'password': PASSWORD})
        self.assertEqual(response.status_code, 403)
        basic = {'Authorization': 'Basic ' + base64.b64encode(('raymond:' + PASSWORD).encode()).decode()}
        self.assertEqual(self.get('/api/context', client, headers=basic).status_code, 401)
        self.assertEqual(self.count(user_sessions), 0)

    def test_pwa_shell_is_public_and_holds_no_user_data(self):
        manifest = self.get('/manifest.webmanifest')
        self.assertEqual(manifest.status_code, 200)
        self.assertEqual(manifest.mimetype, 'application/manifest+json')
        data = json.loads(manifest.data)
        self.assertEqual(data['scope'], '/school-nav/')
        self.assertTrue(data['start_url'].startswith('/school-nav/runs'))
        self.assertEqual({i['sizes'] for i in data['icons']}, {'192x192', '512x512'})
        worker = self.get('/sw.js')
        self.assertEqual(worker.status_code, 200)
        self.assertEqual(worker.headers['Service-Worker-Allowed'], '/school-nav/')
        self.assertNotIn(b"'/school-nav/api", worker.data)   # never caches API responses
        for name in ('offline.html', 'mobile.css', 'pwa.js', 'icon-192.png', 'icon-512.png', 'icon-180.png'):
            with self.subTest(name=name):
                self.assertEqual(self.get('/assets/' + name).status_code, 200)
        for page in (self.get('/login').data,):
            self.assertIn(b'rel="manifest" href="/school-nav/manifest.webmanifest"', page)

    def test_me_shows_own_email_and_organization_only(self):
        self.assertEqual(self.get('/api/me').status_code, 401)
        self.register(email='driver@example.com')
        me = self.get('/api/me').get_json()
        self.assertEqual(me['email'], 'driver@example.com')
        self.assertEqual(me['organizations'], [{'authority': 'Test Authority', 'operator': 'Voyago'}])
        self.assertNotIn('login', me)

    def test_without_google_configuration_the_button_is_not_offered(self):
        app = self.new_app(GOOGLE_CLIENT_SECRET='')
        client = app.test_client()
        page = self.get('/login', client)
        self.assertNotIn(b'href="/school-nav/auth/google/start"', page.data)
        self.assertEqual(self.get('/auth/google/start', client).status_code, 503)


if __name__ == '__main__':
    unittest.main()
