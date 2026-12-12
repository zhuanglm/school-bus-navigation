"""PDF parsing preview with an authenticated, TLS-only real-upload mode."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import hmac
from io import BytesIO
import json
import os
import re
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
import threading
import time

from flask import Flask, g, jsonify, make_response, request, send_file, session, redirect, render_template_string
from datetime import timedelta
from . import auth
from .approval import activate, approval_status, approve, create_revision
from .demo_pdf import demo_pdf
from . import format_lab
from .review import accept_conflict, checks, decide_point, request_recheck
from .store import StoreError, library, save_run, stop_student_summary, update_vehicle, version_view
from .student_view import redact_result

ROOT = Path(__file__).resolve().parents[1]

# PRD 5.1.1 / ARCHITECTURE 5.8: three simplified body groups plus explicit unknown;
# wheelchair is a separate yes/no/unknown setting, never a fourth body type.
VEHICLE_BODY_GROUPS = ('MINIVAN', 'MINIBUS', 'BIG_YELLOW', 'UNKNOWN')
WHEELCHAIR_VALUES = {'true': True, 'false': False, 'unknown': None}
# Platform-maintained organisation list (PRD 2.1). Users pick from it; they
# cannot create authorities or companies. Override with ORG_CONTEXT (JSON).
DEFAULT_ORG_CONTEXT = {
    'authorities': [{'code': 'OSTA', 'name': 'Ottawa Student Transportation Authority'}],
    'operators': [{'code': 'VOYAGO', 'name': 'Voyago', 'aliases': ['VOYAGO'], 'authorities': ['OSTA']}],
    'default_authority': 'OSTA',
    'default_operator': 'VOYAGO',
}


def operator_check(pdf_operator, operator):
    """Standard name plus maintained aliases only; no fuzzy similarity (PRD 2.4)."""
    raw = ' '.join((pdf_operator or '').upper().split())
    if not raw:
        return 'unrecognized'
    names = {operator['name'].upper(), *(a.upper() for a in operator.get('aliases', []))}
    return 'match' if raw in names else 'mismatch'


def init_storage(app):
    """Refuse to start on an unsafe runtime, an outdated schema or missing keys."""
    from .crypto import FieldCipher
    from .db import check_runtime, make_engine
    from .manage import schema_state
    engine = make_engine(app.config['DATABASE_URL'])
    check_runtime(engine)
    state = schema_state(engine, app.config['DATABASE_URL'])
    if not state['at_head']:
        raise RuntimeError('database_schema_not_at_head')
    app.extensions['db'] = engine
    app.extensions['cipher'] = app.config.get('FIELD_CIPHER') or FieldCipher.from_directory()


BACKUP_STALE_SECONDS = 36 * 3600


def storage_health(app):
    if 'db' not in app.extensions:
        return dict(enabled=False)
    status_file = Path(app.config['STATE_DIR']) / 'backup-status.json'
    try:
        status = json.loads(status_file.read_text())
    except (OSError, ValueError):
        status = {}
    last = status.get('last_success_at')
    age = time.time() - time.mktime(time.strptime(last, '%Y-%m-%dT%H:%M:%SZ')) + time.timezone if last else None
    # Only times and states: no paths, error text or data.
    return dict(enabled=True, backup_last_success_at=last,
                backup_stale=age is None or age > BACKUP_STALE_SECONDS,
                backup_prune_ok=status.get('prune_ok'), backup_offsite=bool(status.get('offsite')))


def create_app(config=None):
    app = Flask(__name__, static_folder=None)
    app.config.update(MAX_CONTENT_LENGTH=5*1024*1024+65536,
                      MAX_JOBS=16, JOB_TTL=1800, PARSE_TIMEOUT=30,
                      REAL_UPLOADS=os.environ.get('REAL_UPLOADS') == '1',
                      UPLOAD_USER=os.environ.get('UPLOAD_USER', 'raymond'),
                      UPLOAD_PASSWORD=os.environ.get('UPLOAD_PASSWORD', ''),
                      SECRET_KEY=os.environ.get('SESSION_SECRET') or secrets.token_hex(32),
                      SESSION_COOKIE_NAME='school_nav_session', SESSION_COOKIE_SECURE=True,
                      SESSION_COOKIE_HTTPONLY=True, SESSION_COOKIE_SAMESITE='Lax',
                      PERMANENT_SESSION_LIFETIME=timedelta(days=30),
                      ORG_CONTEXT=json.loads(os.environ['ORG_CONTEXT']) if os.environ.get('ORG_CONTEXT') else DEFAULT_ORG_CONTEXT,
                      DATABASE_URL=os.environ.get('SCHOOL_NAV_DATABASE_URL'),
                      # Logins allowed to import and enable parser format configs; default: the upload account.
                      FORMAT_ADMINS=[x.strip() for x in os.environ.get('SCHOOL_NAV_FORMAT_ADMINS', '').split(',') if x.strip()],
                      STATE_DIR=os.environ.get('SCHOOL_NAV_STATE_DIR', '/var/lib/school-nav'),
                      # Google sign-in (ARCHITECTURE 8.4). Without both values the Google button is not offered.
                      GOOGLE_CLIENT_ID=os.environ.get('GOOGLE_CLIENT_ID', ''),
                      GOOGLE_CLIENT_SECRET=os.environ.get('GOOGLE_CLIENT_SECRET', ''),
                      # Fixed external base, e.g. https://host:5050/school-nav; the callback is built from it only.
                      PUBLIC_BASE_URL=os.environ.get('PUBLIC_BASE_URL', '').rstrip('/'),
                      # The temporary admin account's password login (and API Basic auth).
                      PASSWORD_LOGIN=os.environ.get('PASSWORD_LOGIN', '1') != '0',
                      SESSION_DAYS=7, OIDC_HTTP=None)
    if config:
        app.config.update(config)
    if app.config['DATABASE_URL']:
        init_storage(app)
    sample = demo_pdf()
    demo_hash = hashlib.sha256(sample).digest()
    jobs, lock = {}, threading.Lock()
    executor = ThreadPoolExecutor(max_workers=1)
    app.extensions['parse_executor'] = executor

    if app.config['REAL_UPLOADS'] and len(app.config['UPLOAD_PASSWORD']) < 20:
        raise RuntimeError('Real uploads require a strong access password')

    def google(callback_path="/auth/google/callback"):
        """The Google provider when it is configured and accounts can be stored, else None."""
        c = app.config
        if not (c['GOOGLE_CLIENT_ID'] and c['GOOGLE_CLIENT_SECRET'] and c['PUBLIC_BASE_URL'] and 'db' in app.extensions):
            return None
        key = 'google' if callback_path == '/auth/google/callback' else 'google_legacy_callback'
        if key not in app.extensions:
            app.extensions[key] = auth.GoogleProvider(
                c['GOOGLE_CLIENT_ID'], c['GOOGLE_CLIENT_SECRET'], c['PUBLIC_BASE_URL'] + callback_path,
                http=c['OIDC_HTTP'])
        return app.extensions[key]

    def set_cookie(response, name, value, seconds):
        response.set_cookie(name, value, max_age=seconds, secure=True, httponly=True, samesite='Lax',
                            path=auth.COOKIE_PATH)

    OPEN_ENDPOINTS = {'login', 'login_submit', 'asset', 'google_start', 'google_callback', 'register_page',
                      'register_submit', 'legacy_page', 'home', 'legacy_library'}

    @app.before_request
    def protect_real_uploads():
        g.login = None
        if 'db' in app.extensions:
            g.login = auth.session_login(app.extensions['db'], request.cookies.get(auth.SESSION_COOKIE))
        if not app.config['REAL_UPLOADS']:
            return None
        # Nginx overwrites this header; Gunicorn binds only to loopback.
        if request.headers.get('X-Forwarded-Proto') != 'https' and not request.is_secure:
            return jsonify(error='https_required'), 403
        if request.endpoint in OPEN_ENDPOINTS:
            return None
        if g.login is None and 'db' not in app.extensions and session.get('authenticated'):
            g.login = app.config['UPLOAD_USER']   # no database: the single configured account only
        if g.login:
            if request.method not in {'GET', 'HEAD', 'OPTIONS'}:
                expected = 'https://' + request.host
                if request.headers.get('Origin') != expected:
                    return jsonify(error='invalid_origin'), 403
            return None
        # Basic authentication for existing API clients: the temporary admin account only.
        basic = request.authorization
        if (app.config['PASSWORD_LOGIN'] and request.path.startswith('/api/') and basic
                and basic.type.lower() == 'basic'
                and hmac.compare_digest((basic.username or '').encode(), app.config['UPLOAD_USER'].encode())
                and hmac.compare_digest((basic.password or '').encode(), app.config['UPLOAD_PASSWORD'].encode())):
            if 'db' in app.extensions and not auth.is_active(app.extensions['db'], app.config['UPLOAD_USER']):
                return jsonify(error='account_disabled'), 403
            g.login = app.config['UPLOAD_USER']
            return None
        if request.endpoint in {'index', 'desktop_upload', 'asset', 'library_page', 'version_page', 'formats_page'}:
            return redirect('/school-nav/login')
        return jsonify(error='authentication_required'), 401

    LOGIN_ERRORS = {'state_mismatch': '登录页面已过期或不是从本浏览器发起的，请重新登录。',
                    'state_used': '这个登录链接已经用过了，请重新登录。',
                    'state_expired': '登录超时，请重新登录。',
                    'token_invalid': 'Google 返回的登录信息无法验证，请重新登录。',
                    'nonce_mismatch': 'Google 返回的登录信息无法验证，请重新登录。',
                    'token_exchange_failed': '暂时无法完成 Google 登录，请稍后再试。',
                    'account_disabled': '这个账号已停用。',
                    'access_denied': '已取消 Google 登录。',
                    'company_required': '请选择运输局和公司。',
                    'google_unavailable': 'Google 登录暂不可用。'}

    def login_page(error='', status=200):
        if 'csrf' not in session:
            session['csrf'] = secrets.token_urlsafe(32)
        html = render_template_string((ROOT/'backend/web/login.html').read_text(), csrf=session['csrf'],
                                      username=app.config['UPLOAD_USER'], error=error,
                                      google=google() is not None, password_login=app.config['PASSWORD_LOGIN'])
        return html, status

    def signed_in(login, method):
        """Start a session for login and send the browser to the app."""
        if 'db' not in app.extensions:
            session.clear()
            session['authenticated'] = True
            return redirect('/school-nav/runs', code=303)
        token, _ = auth.start_session(app.extensions['db'], login, method, app.config['SESSION_DAYS'])
        session.clear()
        response = redirect('/school-nav/runs', code=303)
        set_cookie(response, auth.SESSION_COOKIE, token, app.config['SESSION_DAYS'] * 86400)
        response.delete_cookie(auth.BROWSER_COOKIE, path=auth.COOKIE_PATH)
        return response

    @app.get('/login')
    def login():
        return login_page()

    @app.post('/login')
    def login_submit():
        if not app.config['PASSWORD_LOGIN']:
            return login_page('密码登录已关闭。', 403)
        if not session.get('csrf') or not hmac.compare_digest(request.form.get('csrf', ''), session['csrf']):
            return login_page('页面已过期，请刷新后重试。', 400)
        if (not hmac.compare_digest(request.form.get('username', '').encode(), app.config['UPLOAD_USER'].encode())
                or not hmac.compare_digest(request.form.get('password', '').encode(), app.config['UPLOAD_PASSWORD'].encode())):
            return login_page('用户名或密码不正确。', 401)
        try:
            return signed_in(app.config['UPLOAD_USER'], 'password')
        except auth.SignInError as e:
            return login_page(LOGIN_ERRORS.get(e.code, '登录失败。'), 403)

    @app.get('/auth/google/start')
    def google_start():
        provider = google()
        if provider is None:
            return login_page(LOGIN_ERRORS['google_unavailable'], 503)
        state, browser, nonce, verifier = auth.start_attempt(app.extensions['db'])
        response = redirect(provider.authorize_url(state, nonce, verifier), code=303)
        set_cookie(response, auth.BROWSER_COOKIE, browser, auth.ATTEMPT_MINUTES * 60)
        return response

    @app.get('/auth/google/callback')
    @app.get('/upload/auth/google/callback')
    def google_callback():
        # Finish already-issued old callback codes with their original redirect_uri.
        provider = google('/upload/auth/google/callback' if request.path.startswith('/upload/')
                          else '/auth/google/callback')
        if provider is None:
            return login_page(LOGIN_ERRORS['google_unavailable'], 503)
        engine = app.extensions['db']
        try:
            attempt = auth.consume_attempt(engine, 'LOGIN', request.args.get('state', ''),
                                           request.cookies.get(auth.BROWSER_COOKIE, ''))
            if request.args.get('error'):
                raise auth.SignInError('access_denied')
            sub, email, name = provider.identity(request.args.get('code', ''), attempt.code_verifier, attempt.nonce)
            login_name = auth.find_identity(engine, 'google', sub, email, name)
            if login_name:
                return signed_in(login_name, 'google')
        except auth.SignInError as e:
            return login_page(LOGIN_ERRORS.get(e.code, '登录失败，请重新登录。'), 400)
        # First sign-in: a one-time registration bound to this browser; no account exists yet.
        token, browser, _, _ = auth.start_attempt(engine, 'REGISTER', subject=sub, email=email, display_name=name)
        response = redirect('/school-nav/register?t=' + token, code=303)
        set_cookie(response, auth.BROWSER_COOKIE, browser, auth.ATTEMPT_MINUTES * 60)
        return response

    def register_form(token, error='', status=200):
        if 'csrf' not in session:
            session['csrf'] = secrets.token_urlsafe(32)
        pending = auth.peek_registration(app.extensions['db'], token, request.cookies.get(auth.BROWSER_COOKIE, ''))
        if pending is None:
            return login_page('注册页面已过期，请重新用 Google 登录。', 400)
        html = render_template_string((ROOT/'backend/web/register.html').read_text(), csrf=session['csrf'],
                                      token=token, error=error, email=pending.email or '',
                                      companies=auth.companies(app.extensions['db'], app.config['ORG_CONTEXT']))
        return html, status

    @app.get('/register')
    def register_page():
        if google() is None:
            return login_page(LOGIN_ERRORS['google_unavailable'], 503)
        return register_form(request.args.get('t', ''))

    @app.post('/register')
    def register_submit():
        if google() is None:
            return login_page(LOGIN_ERRORS['google_unavailable'], 503)
        token = request.form.get('t', '')
        if not session.get('csrf') or not hmac.compare_digest(request.form.get('csrf', ''), session['csrf']):
            return register_form(token, '页面已过期，请刷新后重试。', 400)
        engine = app.extensions['db']
        pending = auth.peek_registration(engine, token, request.cookies.get(auth.BROWSER_COOKIE, ''))
        if pending is None:
            return login_page('注册页面已过期，请重新用 Google 登录。', 400)
        try:
            login_name = auth.register(engine, pending, request.form.get('company', ''), app.config['ORG_CONTEXT'])
            return signed_in(login_name, 'google')
        except auth.SignInError as e:
            if e.code == 'company_required':
                return register_form(token, LOGIN_ERRORS['company_required'], 400)
            return login_page(LOGIN_ERRORS.get(e.code, '注册失败，请重新登录。'), 400)

    @app.post('/api/logout')
    def logout():
        if 'db' in app.extensions:
            auth.end_session(app.extensions['db'], request.cookies.get(auth.SESSION_COOKIE))
        session.clear()
        response = jsonify(status='ok')
        response.delete_cookie(auth.SESSION_COOKIE, path=auth.COOKIE_PATH)
        return response

    @app.after_request
    def headers(response):
        response.headers['Cache-Control'] = 'no-store'
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self'; object-src 'none'; frame-ancestors 'none'"
        return response

    @app.errorhandler(413)
    def too_large(error):
        return jsonify(error='file_too_large'), 413

    @app.get('/api/health')
    def health():
        return jsonify(status='ok', mode='real_pdf' if app.config['REAL_UPLOADS'] else 'synthetic_only',
                       real_uploads_enabled=app.config['REAL_UPLOADS'],
                       storage=storage_health(app))

    def user_org():
        """The organisation list narrowed to the current user's memberships (PRD 2.1)."""
        org = app.config['ORG_CONTEXT']
        pairs = allowed_pairs()
        if pairs is None:
            return org
        operators_ = [dict(o, authorities=[a for a in o.get('authorities', []) if (a, o['code']) in pairs])
                      for o in org['operators']]
        operators_ = [o for o in operators_ if o['authorities']]
        codes = {a for o in operators_ for a in o['authorities']}
        authorities_ = [a for a in org['authorities'] if a['code'] in codes]
        out = dict(org, authorities=authorities_, operators=operators_)
        if org.get('default_authority') not in codes:
            out['default_authority'] = authorities_[0]['code'] if authorities_ else None
        if org.get('default_operator') not in {o['code'] for o in operators_}:
            out['default_operator'] = operators_[0]['code'] if operators_ else None
        return out

    @app.get('/api/me')
    def me():
        login = current_login()
        if 'db' not in app.extensions:
            return jsonify(email=None, display_name=None, organizations=[])
        return jsonify(auth.profile(app.extensions['db'], login))

    @app.get('/api/context')
    def context():
        return jsonify(dict(user_org(), vehicle_body_groups=list(VEHICLE_BODY_GROUPS)))

    def selected_org(form):
        org = user_org()
        authority = next((a for a in org['authorities'] if a['code'] == form.get('authority')), None)
        operator = next((o for o in org['operators'] if o['code'] == form.get('operator')), None)
        if not authority or not operator or authority['code'] not in operator.get('authorities', []):
            return None
        return authority, operator

    @app.get('/api/demo.pdf')
    def demo():
        # Synthetic sample is a development aid only; real-upload mode has no download.
        if app.config['REAL_UPLOADS']:
            return jsonify(error='not_found'), 404
        return send_file(BytesIO(sample), mimetype='application/pdf',
                         download_name='synthetic-voyago.pdf', as_attachment=True)

    def worker_env():
        # The worker reads the enabled format configs itself; give it this app's database.
        env = dict(os.environ)
        env.pop('SCHOOL_NAV_DATABASE_URL', None)
        if app.config['DATABASE_URL']:
            env['SCHOOL_NAV_DATABASE_URL'] = app.config['DATABASE_URL']
        return env

    def run_worker(args, timeout):
        child = subprocess.run([sys.executable, '-m', 'backend.parser_worker', *args],
                               cwd=ROOT, capture_output=True, env=worker_env(), timeout=timeout)
        if child.returncode != 0 or len(child.stdout) > 8*1024*1024:
            return None
        return json.loads(child.stdout)

    def process(job_id, content, preferences, org):
        with lock:
            jobs[job_id]['status'] = 'parsing'
            owner = jobs[job_id].get('owner')
        try:
            with tempfile.TemporaryDirectory(prefix='school-nav-upload-') as temp:
                path = Path(temp)/'input.pdf'
                path.write_bytes(content)
                path.chmod(0o600)
                # Step 1: the PDF is parsed in an isolated process that never reads the database.
                result = run_worker([str(path), '--parse-only'], app.config['PARSE_TIMEOUT']) \
                    or dict(status='failed', error='parse_failed')
                if result.get('status') != 'failed':
                    authority, operator = org
                    check = operator_check((result.get('header') or {}).get('operator'), operator)
                    if check == 'mismatch':
                        # Explicitly another company's route book: reject, keep no content.
                        result = dict(status='failed', error='operator_mismatch')
                    else:
                        result['upload_context'] = dict(authority=authority, operator=dict(code=operator['code'], name=operator['name']),
                                                        operator_check=check)
                        # User choices are upload preferences, not PDF facts; each Run gets them as an editable default.
                        result['upload_preferences'] = preferences
                        for run in result.get('runs', []):
                            run['vehicle'] = dict(body_group=preferences['vehicle_body_group'],
                                                  wheelchair_accessible=preferences['wheelchair_accessible'],
                                                  source='upload_default', pdf_body_group=None)
                        # Progress for the page: the Run codes found so far (no student data), then the map step.
                        with lock:
                            jobs[job_id].update(status='mapping', runs_found=[r.get('run') for r in result.get('runs', [])])
                        result = map_preview(result, authority, operator, owner, Path(temp))
        except subprocess.TimeoutExpired:
            result = dict(status='failed', error='parse_timeout')
        except Exception:
            result = dict(status='failed', error='parse_failed')
        with lock:
            jobs[job_id].update(status=result['status'], result=result)

    def map_preview(result, authority, operator, owner, temp):
        """Step 2, after the organisation check: positions from the database, then the shared route pipeline."""
        if not result.get('runs'):
            return result
        positions, choices = {}, {}
        if 'db' in app.extensions:
            from .route_pipeline import preview_inputs
            try:
                positions, choices = preview_inputs(app.extensions['db'], owner, authority['code'], operator['code'], result)
            except Exception:
                result['positions_error'] = 'positions_unavailable'   # the map is still built from the route book
        job = temp/'map-input.json'
        job.write_text(json.dumps(dict(result=result, positions=positions), ensure_ascii=False), encoding='utf-8')
        job.chmod(0o600)
        mapped = run_worker(['--map', str(job)], app.config['PARSE_TIMEOUT'])
        if mapped is None:
            result['map_error'] = 'map_generation_failed'
            return result
        if choices:
            from .route_pipeline import mark_library_choices
            mark_library_choices(mapped, choices)
        return mapped

    @app.post('/api/uploads')
    def upload():
        file = request.files.get('file')
        if file is None:
            return jsonify(error='file_required'), 400
        content = file.read(5*1024*1024+1)
        if len(content)>5*1024*1024:
            return jsonify(error='file_too_large'), 413
        if not content.startswith(b'%PDF-'):
            return jsonify(error='pdf_required'), 415
        org = selected_org(request.form)
        if org is None:
            return jsonify(error='organization_required'), 400
        body_group = request.form.get('vehicle_body_group', '')
        wheelchair = request.form.get('wheelchair_accessible', 'unknown')
        if body_group not in VEHICLE_BODY_GROUPS:
            return jsonify(error='vehicle_body_group_required'), 400
        if wheelchair not in WHEELCHAIR_VALUES:
            return jsonify(error='invalid_wheelchair'), 400
        preferences = dict(vehicle_body_group=body_group, wheelchair_accessible=WHEELCHAIR_VALUES[wheelchair])
        if not app.config['REAL_UPLOADS'] and not hmac.compare_digest(hashlib.sha256(content).digest(), demo_hash):
            return jsonify(error='synthetic_only'), 403
        with lock:
            now = time.monotonic()
            stale = [key for key,value in jobs.items()
                     if now-value['created']>app.config['JOB_TTL']
                     and value['status'] not in {'queued','parsing','mapping'}]
            for key in stale:
                del jobs[key]
            if len(jobs)>=app.config['MAX_JOBS']:
                return jsonify(error='queue_full'), 429
            job_id, token = secrets.token_urlsafe(24), secrets.token_urlsafe(32)
            jobs[job_id] = dict(created=now, token=token, status='queued', owner=current_login(),
                                sha256=hashlib.sha256(content).hexdigest(), size=len(content))
        executor.submit(process, job_id, content, preferences, org)
        return jsonify(job_id=job_id, job_token=token, status='queued'), 202

    @app.get('/api/jobs/<job_id>')
    def job(job_id):
        with lock:
            current=jobs.get(job_id)
            token=request.headers.get('X-Job-Token','')
            if current is None or not hmac.compare_digest(token,current['token']) \
                    or current.get('owner') != current_login():
                return jsonify(error='not_found'),404
            if time.monotonic()-current['created']>app.config['JOB_TTL']:
                return jsonify(error='expired'),410
            # Before display is authorised, the browser gets counts per stop, never student names (PRD 11).
            return jsonify(status=current['status'], runs_found=current.get('runs_found'),
                           result=redact_result(current.get('result')))

    # --- Persistence: per-Run save, accessible Run library, saved versions ---

    def current_login():
        # The signed-in user (session, or the temporary admin via password/Basic). Without real-upload
        # mode (local synthetic demo) the configured account is used.
        login = g.get('login')
        if login:
            return login
        if app.config['REAL_UPLOADS']:
            raise StoreError('authentication_required', 401)
        return app.config['UPLOAD_USER']

    def allowed_pairs():
        """(authority, operator) codes the current user belongs to; None when accounts are not stored."""
        if 'db' not in app.extensions:
            return None
        return auth.memberships(app.extensions['db'], current_login())

    def storage():
        if 'db' not in app.extensions:
            raise StoreError('storage_disabled', 503)
        return app.extensions['db'], app.extensions['cipher']

    @app.errorhandler(StoreError)
    def store_error(error):
        return jsonify(error=error.code, **error.extra), error.status

    @app.post('/api/jobs/<job_id>/runs/<int:run_index>/compare')
    @app.post('/api/jobs/<job_id>/runs/<int:run_index>/save')
    def save_run_draft(job_id, run_index):
        engine, cipher = storage()
        body = request.get_json(silent=True) or {}
        with lock:
            current = jobs.get(job_id)
            token = request.headers.get('X-Job-Token', '')
            live = current if current is not None and hmac.compare_digest(token, current['token']) \
                and current.get('owner') == current_login() \
                and time.monotonic() - current['created'] <= app.config['JOB_TTL'] else None
            snapshot = dict(live) if live and live.get('status') == 'needs_review' else None
        if request.path.endswith('/compare') and snapshot is None:
            raise StoreError('expired', 410)
        receipt = save_run(engine, cipher, current_login(), job_id, run_index,
                           request.headers.get('Idempotency-Key', ''),
                           dict(body_group=body.get('body_group'),
                                wheelchair_accessible=body.get('wheelchair_accessible'),
                                decision=body.get('decision'),
                                baseline_version_id=body.get('baseline_version_id'),
                                route=body.get('route') or None), snapshot,
                           compare_only=request.path.endswith('/compare'))
        return jsonify(receipt)

    @app.get('/api/library')
    def run_library():
        engine, _ = storage()
        return jsonify(runs=library(engine, current_login()))

    road_cache = {}

    def road_context(coords):
        """Local road lines and street names around the version's own coordinates, for drawing and placement."""
        folder = os.environ.get('MAP_DATA_DIR')
        if not coords or not folder or not Path(folder).is_dir():
            return [], []
        from .map_builder import RoadMap
        from .recheck import map_fingerprint
        key = (folder, map_fingerprint(folder))
        with lock:
            if key not in road_cache:
                road_cache.clear()
                road_cache[key] = RoadMap(folder)  # read-only here: lines and labels only, never routed
            roads = road_cache[key]
        xmin, xmax = min(p[0] for p in coords), max(p[0] for p in coords)
        ymin, ymax = min(p[1] for p in coords), max(p[1] for p in coords)
        pad_x, pad_y = max(.01, (xmax - xmin) * .5), max(.01, (ymax - ymin) * .5)
        lines = [line for line in roads.context if max(p[0] for p in line) >= xmin - pad_x and min(p[0] for p in line)
                 <= xmax + pad_x and max(p[1] for p in line) >= ymin - pad_y and min(p[1] for p in line) <= ymax + pad_y]
        return lines, roads.labels_within(xmin - pad_x, xmax + pad_x, ymin - pad_y, ymax + pad_y)

    @app.get('/api/versions/<version_id>')
    def saved_version(version_id):
        engine, _ = storage()
        view = version_view(engine, current_login(), version_id)
        coords = [c['coordinates'] for s in view['run']['stops'] for c in s['candidates']]
        coords += [s['map']['coordinates'] for s in view['run']['stops'] if s['map'].get('coordinates')]
        view['run']['map']['context'], view['run']['map']['labels'] = road_context(coords)
        return jsonify(view)

    @app.get('/api/versions/<version_id>/stops/<stop_id>/students')
    def saved_stop_students(version_id, stop_id):
        engine, cipher = storage()
        response = jsonify(summary=stop_student_summary(engine, current_login(), version_id, stop_id))
        response.headers['Cache-Control'] = 'no-store'
        return response

    def if_match():
        try:
            return int(request.headers.get('If-Match', '').strip('"'))
        except ValueError:
            raise StoreError('if_match_required', 428)

    @app.put('/api/versions/<version_id>/vehicle')
    def saved_vehicle(version_id):
        engine, _ = storage()
        body = request.get_json(silent=True) or {}
        return jsonify(update_vehicle(engine, current_login(), version_id, if_match(),
                                      request.headers.get('Idempotency-Key', ''), body.get('body_group'),
                                      body.get('wheelchair_accessible'), body.get('basis')))

    # --- Point review (PR 3): decisions, accepted differences, rechecks ---

    @app.patch('/api/versions/<version_id>/points/<point_id>')
    def point_decision(version_id, point_id):
        engine, _ = storage()
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            return jsonify(error='invalid_body'), 422
        return jsonify(decide_point(engine, current_login(), version_id, point_id, if_match(),
                                    request.headers.get('Idempotency-Key', ''), body))

    @app.post('/api/versions/<version_id>/conflicts/<conflict_id>/accept')
    def conflict_accept(version_id, conflict_id):
        engine, _ = storage()
        body = request.get_json(silent=True) or {}
        return jsonify(accept_conflict(engine, current_login(), version_id, conflict_id, if_match(),
                                       request.headers.get('Idempotency-Key', ''), body.get('basis')))

    @app.post('/api/versions/<version_id>/recheck')
    def version_recheck(version_id):
        engine, _ = storage()
        return jsonify(request_recheck(engine, current_login(), version_id, if_match(),
                                       request.headers.get('Idempotency-Key', '')))

    @app.get('/api/versions/<version_id>/checks')
    def version_checks(version_id):
        engine, _ = storage()
        return jsonify(checks(engine, current_login(), version_id))

    # --- Whole-Run approval, activation and revision drafts (PR 4) ---

    @app.get('/api/versions/<version_id>/approval')
    def version_approval(version_id):
        engine, _ = storage()
        return jsonify(approval_status(engine, current_login(), version_id))

    @app.post('/api/versions/<version_id>/approve')
    def version_approve(version_id):
        engine, _ = storage()
        return jsonify(approve(engine, current_login(), version_id, if_match(),
                               request.headers.get('Idempotency-Key', ''), request.get_json(silent=True) or {}))

    @app.post('/api/versions/<version_id>/activate')
    def version_activate(version_id):
        engine, _ = storage()
        return jsonify(activate(engine, current_login(), version_id, request.headers.get('Idempotency-Key', ''),
                                request.get_json(silent=True) or {}))

    @app.post('/api/versions/<version_id>/revisions')
    def version_revision(version_id):
        engine, cipher = storage()
        return jsonify(create_revision(engine, cipher, current_login(), version_id,
                                       request.headers.get('Idempotency-Key', '')))

    # --- Format lab (docs/PARSER-PLUGINS.md 2.8): one format administrator imports, tries, enables ---

    trials = {}

    def format_admin():
        login = current_login()
        admins = app.config['FORMAT_ADMINS'] or [app.config['UPLOAD_USER']]
        if login in admins:
            return login
        # Also by user ID (ARCHITECTURE 8.4.2); never by e-mail or display name.
        if 'db' in app.extensions:
            from .store import user_id
            with app.extensions['db'].connect() as conn:
                try:
                    if user_id(conn, login) in admins:
                        return login
                except StoreError:
                    pass
        raise StoreError('forbidden', 403)

    @app.get('/api/formats')
    def formats_overview():
        engine, _ = storage()
        format_admin()
        return jsonify(formats=format_lab.overview(engine))

    @app.post('/api/formats/import')
    def formats_import():
        engine, _ = storage()
        login = format_admin()
        text = (request.get_json(silent=True) or {}).get('yaml')
        if not isinstance(text, str) or not text.strip():
            raise StoreError('config_required', 400)
        return jsonify(format_lab.import_config(engine, login, text))

    @app.get('/api/formats/<config_id>/yaml')
    def formats_export(config_id):
        engine, _ = storage()
        format_admin()
        name, text = format_lab.config_text(engine, config_id)
        return send_file(BytesIO(text.encode('utf-8')), mimetype='text/yaml; charset=utf-8',
                         download_name=f'{name}.yaml', as_attachment=True)

    @app.post('/api/formats/<config_id>/trials')
    def formats_trial(config_id):
        engine, _ = storage()
        login = format_admin()
        _, text = format_lab.config_text(engine, config_id)
        file = request.files.get('file')
        if file is None:
            raise StoreError('file_required', 400)
        content = file.read(5*1024*1024+1)
        if len(content) > 5*1024*1024:
            raise StoreError('file_too_large', 413)
        if not content.startswith(b'%PDF-'):
            raise StoreError('pdf_required', 415)
        try:
            # Same isolation as uploads: a child process with CPU and memory limits; nothing kept.
            with tempfile.TemporaryDirectory(prefix='school-nav-trial-') as temp:
                pdf, cfg = Path(temp)/'sample.pdf', Path(temp)/'config.yaml'
                pdf.write_bytes(content)
                cfg.write_text(text, encoding='utf-8')
                pdf.chmod(0o600)
                child = subprocess.run([sys.executable, '-m', 'backend.parser_worker', str(pdf), '--trial', str(cfg)],
                                       cwd=ROOT, capture_output=True, env=worker_env(),
                                       timeout=app.config['PARSE_TIMEOUT'])
            if child.returncode != 0 or len(child.stdout) > 8*1024*1024:
                raise StoreError('parse_failed', 422)
            trial = json.loads(child.stdout)
        except subprocess.TimeoutExpired:
            raise StoreError('parse_timeout', 422) from None
        if trial.get('status') == 'failed':
            raise StoreError(trial.get('error') or 'parse_failed', 422, detail=trial.get('detail'))
        summary = format_lab.trial_summary(trial, hashlib.sha256(content).hexdigest())
        trial_id = secrets.token_urlsafe(18)
        with lock:
            now = time.monotonic()
            for key in [k for k, v in trials.items() if now - v['created'] > app.config['JOB_TTL']]:
                del trials[key]
            trials[trial_id] = dict(created=now, owner=login, config_id=config_id, summary=summary)
        # Before display is authorised, the page gets counts per stop, never student names (PRD 11).
        return jsonify(trial_id=trial_id, summary=summary, detected=trial['detected'], conflicts=trial['conflicts'],
                       compare=trial.get('compare'), trace=trial['trace'], result=redact_result(trial['result']))

    @app.post('/api/formats/<config_id>/trials/<trial_id>/confirm')
    def formats_confirm(config_id, trial_id):
        engine, _ = storage()
        login = format_admin()
        with lock:
            trial = trials.get(trial_id)
        if trial is None or trial['owner'] != login or trial['config_id'] != config_id \
                or time.monotonic() - trial['created'] > app.config['JOB_TTL']:
            raise StoreError('expired', 410)
        reason = (request.get_json(silent=True) or {}).get('reason')
        return jsonify(format_lab.confirm_sample(engine, login, config_id, trial['summary'], reason))

    @app.post('/api/formats/<config_id>/enable')
    def formats_enable(config_id):
        engine, _ = storage()
        return jsonify(format_lab.enable(engine, format_admin(), config_id, app.config['DATABASE_URL']))

    @app.post('/api/formats/<config_id>/retire')
    def formats_retire(config_id):
        engine, _ = storage()
        return jsonify(format_lab.retire(engine, format_admin(), config_id))

    def page_redirect(path):
        query = request.query_string.decode('ascii')
        return redirect('/school-nav/' + path + ('?' + query if query else ''), code=307)

    @app.get('/')
    def home():
        return page_redirect('runs')

    @app.get('/library')
    def legacy_library():
        return page_redirect('runs')

    @app.route('/upload/', defaults={'legacy': ''}, methods=['GET', 'POST'])
    @app.route('/upload/<path:legacy>', methods=['GET', 'POST'])
    def legacy_page(legacy):
        # Fixed allowlist only; never use a client-provided external return URL.
        pages = {'': 'upload', 'login': 'login', 'register': 'register', 'library': 'runs',
                 'version': 'version', 'formats': 'formats', 'auth/google/start': 'auth/google/start'}
        if legacy in pages and (request.method == 'GET' or legacy in {'login', 'register'}):
            return page_redirect(pages[legacy])
        assets = {'app.js', 'map.js', 'login.js', 'style.css', 'library.js', 'library.css',
                  'version.js', 'review.js', 'formats.js', 'formats.css'}
        if request.method == 'GET' and legacy in assets:
            return page_redirect('assets/' + legacy)
        return jsonify(error='not_found'), 404

    @app.get('/formats')
    def formats_page():
        format_admin()
        return send_file(ROOT/'backend/web/formats.html')

    # The phone app and the desktop web pages live side by side at the same addresses (/runs, /upload):
    # ?ui=mobile|desktop chooses and is remembered in a cookie; otherwise phones and the installed app get
    # the mobile pages and everything else the desktop pages.
    UI_COOKIE = 'school_nav_ui'
    MOBILE_UA = re.compile(r'Mobi|Android|iPhone|iPad|iPod', re.I)

    def ui_choice():
        asked = request.args.get('ui')
        if asked in {'mobile', 'desktop'}:
            return asked, True
        saved = request.cookies.get(UI_COOKIE)
        if saved in {'mobile', 'desktop'}:
            return saved, False
        if request.args.get('source') == 'pwa' or MOBILE_UA.search(request.headers.get('User-Agent', '')):
            return 'mobile', False
        return 'desktop', False

    def ui_page(response, choice, remember):
        response.headers['Vary'] = 'Cookie, User-Agent'
        response.headers['Cache-Control'] = 'no-store'
        if remember:
            response.set_cookie(UI_COOKIE, choice, max_age=365*24*3600, path='/school-nav/', secure=request.is_secure,
                                httponly=True, samesite='Lax')
        return response

    @app.get('/upload')
    def index():
        choice, remember = ui_choice()
        if choice == 'desktop':
            return ui_page(make_response(desktop_upload()), choice, remember)
        # Mobile-first upload, parse result and version comparison (docs/UI-DESIGN.md).
        return ui_page(send_file(ROOT/'backend/web/upload.html'), choice, remember)

    @app.get('/upload/desktop')
    def desktop_upload():
        # The desktop preview (map, original steps, format admin link); also always reachable here.
        try:
            format_admin()
            can_manage_formats = True
        except StoreError:
            can_manage_formats = False
        return render_template_string((ROOT/'backend/web/index.html').read_text(),
                                      can_manage_formats=can_manage_formats)

    @app.get('/runs')
    def library_page():
        choice, remember = ui_choice()
        page = 'library.html' if choice == 'mobile' else 'library-desktop.html'
        return ui_page(send_file(ROOT/'backend/web'/page), choice, remember)

    @app.get('/version')
    def version_page():
        return send_file(ROOT/'backend/web/version.html')

    # The PWA shell (manifest, service worker, icons, offline page) is public: it holds no user data.
    PWA_FILES = {'manifest.webmanifest', 'sw.js', 'offline.html', 'mobile.css', 'pwa.js',
                 'vehicle-big-yellow.svg', 'vehicle-minivan.svg', 'vehicle-minibus.svg',
                 'icon-32.png', 'icon-180.png', 'icon-192.png', 'icon-512.png'}

    @app.get('/assets/<name>')
    @app.get('/<name>')
    def asset(name):
        if name not in {'app.js','map.js','login.js','style.css','library.js','library.css','version.js','review.js','formats.js','formats.css','upload.js','library-desktop.js'} | PWA_FILES:
            return jsonify(error='not_found'),404
        if name == 'manifest.webmanifest':
            return send_file(ROOT/'backend/web'/name, mimetype='application/manifest+json')
        response = send_file(ROOT/'backend/web'/name)
        if name == 'sw.js':
            response.headers['Service-Worker-Allowed'] = '/school-nav/'
        return response

    return app
