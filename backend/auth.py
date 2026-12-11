"""Google sign-in, first sign-in registration and server-side sessions (ARCHITECTURE 8.4).

A Google identity is found by (provider 'google', verified `sub`), never by e-mail. A first sign-in
leads to a one-time registration page; the user, identity and company membership are written in one
transaction, and only then a session starts. Sessions live in `user_sessions`; the cookie holds a
random token whose hash is stored. The temporary admin's password login creates the same kind of
session for that account.
"""
import base64
from datetime import datetime, timedelta, timezone
import hashlib
import secrets
import threading
import time
from urllib.parse import urlencode

import jwt
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from .db import new_id, write_tx
from .db.schema import (authority_operators, oidc_login_states, operators, org_memberships, transport_authorities,
                        user_identities, user_sessions, users)

GOOGLE_DISCOVERY = 'https://accounts.google.com/.well-known/openid-configuration'
GOOGLE_ISSUERS = ('https://accounts.google.com', 'accounts.google.com')
ATTEMPT_MINUTES = 10
SESSION_COOKIE = 'school_nav_sid'
BROWSER_COOKIE = 'school_nav_signin'
COOKIE_PATH = '/school-nav/'


class SignInError(Exception):
    """A sign-in that must not create an account or a session. The code is shown, never token details."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


def _now():
    return datetime.now(timezone.utc)


def _iso(t):
    return t.isoformat(timespec='seconds').replace('+00:00', 'Z')


def _hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Http:
    """The only network access: Google discovery, JWKS and the token endpoint. Tests replace it."""

    def get_json(self, url):
        import requests
        response = requests.get(url, timeout=10)
        response.raise_for_status()
        return response.json()

    def post_form(self, url, data):
        import requests
        response = requests.post(url, data=data, timeout=10)
        if response.status_code >= 400:
            raise SignInError('token_exchange_failed')
        return response.json()


class GoogleProvider:
    def __init__(self, client_id, client_secret, redirect_uri, http=None, discovery_url=GOOGLE_DISCOVERY):
        self.client_id, self.client_secret, self.redirect_uri = client_id, client_secret, redirect_uri
        self.http = http or Http()
        self.discovery_url = discovery_url
        self._cache, self._lock = {}, threading.Lock()

    def _cached(self, key, url, ttl=3600, refresh=False):
        with self._lock:
            hit = self._cache.get(key)
            if hit and not refresh and time.monotonic() - hit[0] < ttl:
                return hit[1]
        value = self.http.get_json(url)
        with self._lock:
            self._cache[key] = (time.monotonic(), value)
        return value

    def config(self):
        return self._cached('discovery', self.discovery_url)

    def authorize_url(self, state, nonce, verifier):
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        params = dict(response_type='code', client_id=self.client_id, redirect_uri=self.redirect_uri,
                      scope='openid email profile', state=state, nonce=nonce,
                      code_challenge=challenge, code_challenge_method='S256', prompt='select_account')
        return self.config()['authorization_endpoint'] + '?' + urlencode(params)

    def _key(self, kid):
        for refresh in (False, True):   # Google rotates keys: refetch once for an unknown key id
            jwks = self._cached('jwks', self.config()['jwks_uri'], refresh=refresh)
            for key in jwks.get('keys', []):
                if key.get('kid') == kid:
                    return jwt.PyJWK(key).key
        raise SignInError('token_invalid')

    def identity(self, code, verifier, nonce):
        """Exchange the code and verify the ID token. Returns (sub, email, name)."""
        tokens = self.http.post_form(self.config()['token_endpoint'], dict(
            grant_type='authorization_code', code=code, redirect_uri=self.redirect_uri,
            client_id=self.client_id, client_secret=self.client_secret, code_verifier=verifier))
        raw = tokens.get('id_token')
        if not raw:
            raise SignInError('token_invalid')
        try:
            header = jwt.get_unverified_header(raw)
            if header.get('alg') != 'RS256':
                raise SignInError('token_invalid')
            claims = jwt.decode(raw, self._key(header.get('kid')), algorithms=['RS256'], audience=self.client_id,
                                options=dict(require=['iss', 'sub', 'aud', 'exp', 'iat']), leeway=60)
        except jwt.PyJWTError:
            raise SignInError('token_invalid') from None
        if claims['iss'] not in GOOGLE_ISSUERS:
            raise SignInError('token_invalid')
        if not secrets.compare_digest(str(claims.get('nonce') or ''), nonce):
            raise SignInError('nonce_mismatch')
        sub = str(claims['sub']).strip()
        if not sub:
            raise SignInError('token_invalid')
        email = claims.get('email') if isinstance(claims.get('email'), str) else None
        name = claims.get('name') if isinstance(claims.get('name'), str) else None
        return sub, (email or None), (name or None)


# --- Sign-in attempts -----------------------------------------------------------------------

def start_attempt(engine, purpose='LOGIN', provider='google', **fields):
    """A one-time attempt bound to a fresh browser token. Returns (state, browser_token, nonce, verifier)."""
    state, browser = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    nonce, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    now = _now()
    with write_tx(engine) as conn:
        # Old attempts are useless after their ten minutes: drop them as new ones start.
        conn.execute(oidc_login_states.delete().where(oidc_login_states.c.expires_at < _iso(now - timedelta(days=1))))
        conn.execute(oidc_login_states.insert().values(
            id=new_id(), purpose=purpose, provider=provider, state_hash=_hash(state), browser_hash=_hash(browser),
            nonce=nonce if purpose == 'LOGIN' else None, code_verifier=verifier if purpose == 'LOGIN' else None,
            created_at=_iso(now), expires_at=_iso(now + timedelta(minutes=ATTEMPT_MINUTES)), **fields))
    return state, browser, nonce, verifier


def consume_attempt(engine, purpose, state, browser):
    """The attempt for this state, used once, only from the browser that started it."""
    if not state or not browser:
        raise SignInError('state_mismatch')
    now = _iso(_now())
    with write_tx(engine) as conn:
        row = conn.execute(select(oidc_login_states).where(oidc_login_states.c.state_hash == _hash(state))).first()
        if row is None or row.purpose != purpose or not secrets.compare_digest(row.browser_hash, _hash(browser)):
            raise SignInError('state_mismatch')
        if row.consumed_at is not None:
            raise SignInError('state_used')
        if row.expires_at < now:
            raise SignInError('state_expired')
        done = conn.execute(update(oidc_login_states).where(
            oidc_login_states.c.id == row.id, oidc_login_states.c.consumed_at.is_(None)).values(consumed_at=now))
        if done.rowcount != 1:
            raise SignInError('state_used')
        return row


def peek_registration(engine, token, browser):
    """The pending registration (not consumed), for showing the form."""
    if not token or not browser:
        return None
    with engine.connect() as conn:
        row = conn.execute(select(oidc_login_states).where(oidc_login_states.c.state_hash == _hash(token))).first()
    if row is None or row.purpose != 'REGISTER' or row.consumed_at is not None or row.expires_at < _iso(_now()) \
            or not secrets.compare_digest(row.browser_hash, _hash(browser)):
        return None
    return row


# --- Users, identities and registration -----------------------------------------------------

def find_identity(engine, provider, subject, email=None, name=None):
    """The active user login for this identity, or None. Refreshes the contact details on the way."""
    with write_tx(engine) as conn:
        row = conn.execute(select(user_identities.c.id, users.c.login, users.c.status)
                           .join(users, users.c.id == user_identities.c.user_id)
                           .where(user_identities.c.provider == provider,
                                  user_identities.c.subject == subject)).first()
        if row is None:
            return None
        if row.status != 'ACTIVE':
            raise SignInError('account_disabled')
        conn.execute(update(user_identities).where(user_identities.c.id == row.id).values(
            last_login_at=_iso(_now()), **({'email': email} if email else {}),
            **({'display_name': name} if name else {})))
        return row.login


def companies(engine, org_context):
    """(authority_operator id, label) pairs a new user may choose: configured and present in the database."""
    allowed = {(a, o['code']) for o in org_context['operators'] for a in o.get('authorities', [])}
    with engine.connect() as conn:
        rows = conn.execute(select(authority_operators.c.id, transport_authorities.c.code.label('a'),
                                   transport_authorities.c.name.label('an'), operators.c.code.label('o'),
                                   operators.c.name.label('on'))
                            .join(transport_authorities,
                                  transport_authorities.c.id == authority_operators.c.authority_id)
                            .join(operators, operators.c.id == authority_operators.c.operator_id)
                            .order_by(transport_authorities.c.code, operators.c.code)).all()
    return [(r.id, f'{r.an} · {r.on}') for r in rows if (r.a, r.o) in allowed]


def register(engine, pending, authority_operator_id, org_context):
    """Create user + identity + membership in one transaction. Returns the login.

    A second submit, or another browser registering the same identity at the same time, ends with the
    one account that won; it is never changed by the later attempt.
    """
    if authority_operator_id not in {c for c, _ in companies(engine, org_context)}:
        raise SignInError('company_required')
    now = _iso(_now())
    login = 'g-' + new_id()
    try:
        with write_tx(engine) as conn:
            existing = conn.execute(select(users.c.login).join(user_identities, user_identities.c.user_id == users.c.id)
                                    .where(user_identities.c.provider == pending.provider,
                                           user_identities.c.subject == pending.subject)).scalar()
            if existing:
                return existing
            user = new_id()
            conn.execute(users.insert().values(id=user, login=login, email=pending.email,
                                               display_name=pending.display_name, created_at=now))
            conn.execute(user_identities.insert().values(
                id=new_id(), user_id=user, provider=pending.provider, subject=pending.subject, email=pending.email,
                display_name=pending.display_name, created_at=now, last_login_at=now))
            conn.execute(org_memberships.insert().values(id=new_id(), user_id=user,
                                                         authority_operator_id=authority_operator_id,
                                                         starts_at=now, is_current=True))
            done = conn.execute(update(oidc_login_states).where(
                oidc_login_states.c.id == pending.id, oidc_login_states.c.consumed_at.is_(None)).values(consumed_at=now))
            if done.rowcount != 1:
                raise SignInError('state_used')
            return login
    except IntegrityError:
        found = find_identity(engine, pending.provider, pending.subject)
        if found:
            return found
        raise


def memberships(engine, login):
    """{(authority code, operator code)} the user currently belongs to."""
    with engine.connect() as conn:
        rows = conn.execute(select(transport_authorities.c.code.label('a'), operators.c.code.label('o'))
                            .select_from(org_memberships)
                            .join(users, users.c.id == org_memberships.c.user_id)
                            .join(authority_operators, authority_operators.c.id == org_memberships.c.authority_operator_id)
                            .join(transport_authorities, transport_authorities.c.id == authority_operators.c.authority_id)
                            .join(operators, operators.c.id == authority_operators.c.operator_id)
                            .where(users.c.login == login, org_memberships.c.is_current.is_(True))).all()
    return {(r.a, r.o) for r in rows}


def profile(engine, login):
    """What the signed-in user sees about themselves: contact fields and current organisations (names only)."""
    with engine.connect() as conn:
        user = conn.execute(select(users.c.id, users.c.email, users.c.display_name)
                            .where(users.c.login == login)).first()
        if user is None:
            return {'email': None, 'display_name': None, 'organizations': []}
        ident = conn.execute(select(user_identities.c.email, user_identities.c.display_name)
                             .where(user_identities.c.user_id == user.id)
                             .order_by(user_identities.c.last_login_at.desc())).first()
        orgs = conn.execute(select(transport_authorities.c.name.label('authority'), operators.c.name.label('operator'))
                            .select_from(org_memberships)
                            .join(authority_operators, authority_operators.c.id == org_memberships.c.authority_operator_id)
                            .join(transport_authorities, transport_authorities.c.id == authority_operators.c.authority_id)
                            .join(operators, operators.c.id == authority_operators.c.operator_id)
                            .where(org_memberships.c.user_id == user.id, org_memberships.c.is_current.is_(True))
                            .order_by(transport_authorities.c.name, operators.c.name)).all()
    return {'email': user.email or (ident.email if ident else None),
            'display_name': user.display_name or (ident.display_name if ident else None),
            'organizations': [{'authority': r.authority, 'operator': r.operator} for r in orgs]}

# --- Sessions -------------------------------------------------------------------------------

def start_session(engine, login, method, days):
    """A new random session for this user. Returns (token, expires datetime)."""
    token, now = secrets.token_urlsafe(32), _now()
    expires = now + timedelta(days=days)
    with write_tx(engine) as conn:
        user = conn.execute(select(users.c.id).where(users.c.login == login, users.c.status == 'ACTIVE')).scalar()
        if user is None:
            raise SignInError('account_disabled')
        conn.execute(user_sessions.insert().values(id=new_id(), token_hash=_hash(token), user_id=user, method=method,
                                                   created_at=_iso(now), expires_at=_iso(expires)))
    return token, expires


def session_login(engine, token):
    """The login of an active, unexpired, unrevoked session, else None."""
    if not token:
        return None
    with engine.connect() as conn:
        row = conn.execute(select(users.c.login).select_from(user_sessions)
                           .join(users, users.c.id == user_sessions.c.user_id)
                           .where(user_sessions.c.token_hash == _hash(token), user_sessions.c.revoked_at.is_(None),
                                  user_sessions.c.expires_at > _iso(_now()), users.c.status == 'ACTIVE')).first()
    return row.login if row else None


def is_active(engine, login):
    """True when this login exists and is ACTIVE (Basic auth has no session to carry the check)."""
    with engine.connect() as conn:
        return conn.execute(select(users.c.id).where(users.c.login == login, users.c.status == 'ACTIVE')).first() \
            is not None


def end_session(engine, token):
    if not token:
        return
    with write_tx(engine) as conn:
        conn.execute(update(user_sessions).where(user_sessions.c.token_hash == _hash(token),
                                                 user_sessions.c.revoked_at.is_(None))
                     .values(revoked_at=_iso(_now())))
