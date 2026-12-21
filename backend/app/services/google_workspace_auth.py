"""Local Google OAuth identity gate for the existing single-owner backend.
Non-owner accounts can authenticate, but cannot access legacy workspace data.
"""
import base64
import contextvars
import hashlib
import hmac
import json
import logging
import os
import secrets
import sqlite3
import time
from pathlib import Path
from urllib.parse import urlencode

import httpx
from fastapi import Request
from backend.app.services import local_account_auth as _local_accounts
from backend.app.services import member_workspace as _member_workspace
# JURISCHRON_MEMBER_WORKSPACE_V1
# JURISCHRON_LOCAL_ACCOUNT_V1
from starlette.responses import JSONResponse, RedirectResponse

from backend.app.services.network_config import PUBLIC_ORIGIN as ORIGIN, SECURE_COOKIE, GOOGLE_AVAILABLE
CALLBACK = ORIGIN + '/api/auth/google/callback'
COOKIE = 'jc_google_session'
STATE_COOKIE = 'jc_google_state'
SESSION_SECONDS = 8 * 60 * 60
PUBLIC = {('GET', '/auth/status'), ('GET', '/auth/google/start'), ('GET', '/auth/google/callback')}
INTERNAL = contextvars.ContextVar('jc_authorized_internal_request', default=None)
LOG = logging.getLogger(__name__)


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def json_response(data, status=200):
    return JSONResponse(data, status_code=status, headers={'Cache-Control': 'no-store', 'Pragma': 'no-cache'})


def redirect(path):
    return RedirectResponse(ORIGIN + path, status_code=303, headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})


def local_directory():
    return Path(os.environ.get('LOCALAPPDATA', str(Path.home() / '.local' / 'share'))) / 'JurisChron_AI' / 'google_auth'


class Store:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.directory.mkdir(parents=True, exist_ok=True)
        self.db = self.directory / 'identity.sqlite3'
        with self.connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS oauth_state (state_hash TEXT PRIMARY KEY, nonce TEXT NOT NULL, verifier TEXT NOT NULL, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS accounts (sub TEXT PRIMARY KEY, email TEXT NOT NULL, name TEXT NOT NULL, created INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS owner_binding (id INTEGER PRIMARY KEY CHECK(id=1), sub TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions (token_hash TEXT PRIMARY KEY, sub TEXT NOT NULL, expires INTEGER NOT NULL);''')

    def connect(self):
        c = sqlite3.connect(self.db, timeout=10)
        c.row_factory = sqlite3.Row
        return c

    def state(self):
        state, nonce, verifier = (secrets.token_urlsafe(32), secrets.token_urlsafe(32), secrets.token_urlsafe(64))
        with self.connect() as c:
            c.execute('DELETE FROM oauth_state WHERE expires <= ?', (int(time.time()),))
            c.execute('INSERT INTO oauth_state VALUES (?,?,?,?)', (digest(state), nonce, verifier, int(time.time()) + 600))
        return state, nonce, verifier

    def consume(self, state):
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM oauth_state WHERE state_hash=?', (digest(state),)).fetchone()
            c.execute('DELETE FROM oauth_state WHERE state_hash=?', (digest(state),))
            return dict(row) if row and row['expires'] > time.time() else None

    def signin(self, claims, config, old_token=''):
        sub, email = claims['sub'], claims['email'].strip().lower()
        name = str(claims.get('name') or email.split('@')[0])[:100]
        token = secrets.token_urlsafe(48)
        now = int(time.time())
        with self.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('INSERT INTO accounts VALUES (?,?,?,?) ON CONFLICT(sub) DO UPDATE SET email=excluded.email, name=excluded.name', (sub, email, name, now))
            if email == config['owner_email']:
                c.execute('INSERT OR IGNORE INTO owner_binding VALUES (1,?)', (sub,))
            c.execute('DELETE FROM sessions WHERE expires <= ? OR token_hash=?', (now, digest(old_token)))
            c.execute('INSERT INTO sessions VALUES (?,?,?)', (digest(token), sub, now + SESSION_SECONDS))
        return token

    def current(self, token, config):
        if not token or len(token) > 256:
            return None
        with self.connect() as c:
            row = c.execute('SELECT a.sub, a.email, a.name, b.sub AS owner_sub FROM sessions s JOIN accounts a ON a.sub=s.sub LEFT JOIN owner_binding b ON b.id=1 WHERE s.token_hash=? AND s.expires>?', (digest(token), int(time.time()))).fetchone()
        if not row:
            return None
        owner = row['sub'] == row['owner_sub'] and row['email'] == config['owner_email']
        return {'id': row['sub'], 'email': row['email'], 'name': row['name'], 'role': 'owner' if owner else 'member', 'workspace_ready': bool(owner)}

    def revoke(self, token):
        if token:
            with self.connect() as c:
                c.execute('DELETE FROM sessions WHERE token_hash=?', (digest(token),))


def config_from(directory):
    with (Path(directory) / 'config.json').open(encoding='utf-8-sig') as f:
        cfg = json.load(f)
    if not all(isinstance(cfg.get(k), str) and cfg[k] for k in ('client_id', 'client_secret', 'owner_email')):
        raise ValueError('Missing Google settings')
    if not cfg['owner_email'].endswith('@gmail.com') or not cfg['client_id'].endswith('.apps.googleusercontent.com'):
        raise ValueError('Invalid local Google configuration')
    return cfg


def exchange(code, flow, cfg):
    # Google authentication, no Gmail API or mailbox permissions.
    from google.oauth2 import id_token
    from google.auth.transport.requests import Request as GoogleRequest
    with httpx.Client(timeout=20, follow_redirects=False) as client:
        result = client.post('https://oauth2.googleapis.com/token', data={
            'code': code, 'client_id': cfg['client_id'], 'client_secret': cfg['client_secret'],
            'redirect_uri': CALLBACK, 'grant_type': 'authorization_code', 'code_verifier': flow['verifier'],
        })
        result.raise_for_status()
        raw = result.json()['id_token']
    return id_token.verify_oauth2_token(
        raw,
        GoogleRequest(),
        cfg['client_id'],
        clock_skew_in_seconds=30
    )


def valid_claims(claims, flow, cfg):
    # Signature, expiry and audience also checked by Google's verifier above.
    return (isinstance(claims, dict) and claims.get('iss') in ('accounts.google.com', 'https://accounts.google.com')
            and claims.get('aud') == cfg['client_id'] and claims.get('email_verified') is True
            and isinstance(claims.get('nonce'), str) and hmac.compare_digest(claims['nonce'], flow['nonce'])
            and isinstance(claims.get('email'), str) and '@' in claims['email']
            and isinstance(claims.get('sub'), str) and 0 < len(claims['sub']) <= 255)



# JC_OWNER_PDF_AUTH_V1 — grant only existing, authenticated, in-process report operations.
import re as _jc_report_re
_JC_REPORT_ID = r'[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}'
_JC_REPORT_FLOW = contextvars.ContextVar('jc_owner_report_flow',default=None)
_JC_REPORT_ENTRY = frozenset(('/chat','/chat/memory','/advanced/multilingual'))

def _jc_report_case(method,path):
    match = _jc_report_re.fullmatch(r'/cases/('+_JC_REPORT_ID+r')/report\.pdf',path) if method=='GET' else None
    return match.group(1).lower() if match else None

def _jc_report_dependency(method,path,case):
    # Exact existing report-service dependencies. No writes, downloads,
    # uploads, member APIs, Learning Studio or account-management routes.
    if method=='POST' and path in ('/ask','/compare-evidence'):
        return True
    if method=='GET' and path.lower()==('/timeline/'+case):
        return True
    if method=='GET' and path.lower() in {
        '/cases/'+case+'/evidence-recommendations',
        '/cases/'+case+'/preparation',
        '/cases/'+case+'/legal-references',
    }:return True
    return method=='POST' and path.lower()==('/cases/'+case+'/similar-judgments')

class WorkspaceGate:
    def __init__(self, app, store, cfg):
        self.app, self.store, self.cfg = app, store, cfg

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'lifespan':
            return await self.app(scope, receive, send)
        if scope['type'] == 'websocket':
            # No WebSocket app routes were audited, so deny them by default.
            await send({'type': 'websocket.close', 'code': 4403})
            return
        if scope['type'] != 'http':
            return
        req = Request(scope, receive=receive)
        method, path = req.method, scope.get('path', '')
        # The context is set only after an authenticated owner request.
        # This is not an HTTP header, cookie override, or public-route exception.
        _jc_report_parent = INTERNAL.get()
        if _jc_report_parent and _jc_report_parent.get('active') and _jc_report_parent.get('owner'):
            report_case = _jc_report_case(method,path)
            flow = _JC_REPORT_FLOW.get()
            active_case = flow.get('case') if flow and flow.get('active') and flow.get('parent') is _jc_report_parent else _jc_report_parent.get('direct_report_case')
            if report_case and _jc_report_parent.get('outer_path') in _JC_REPORT_ENTRY and not active_case:
                child = {'case': report_case, 'active': True, 'parent': _jc_report_parent}
                report_marker = _JC_REPORT_FLOW.set(child)
                try:
                    return await self.app(scope, receive, send)
                finally:
                    child['active'] = False
                    _JC_REPORT_FLOW.reset(report_marker)
            if active_case and _jc_report_dependency(method,path,active_case):
                return await self.app(scope, receive, send)
        # Existing memory and multilingual modules invoke /chat with ASGITransport.
        # Only an active authenticated outer owner request can authorize that subcall.
        nested = INTERNAL.get()
        if nested and nested['active'] and method == 'POST' and path == '/chat':
            return await self.app(scope, receive, send)
        if (method, path) in _local_accounts.PUBLIC_ROUTES:
            if req.headers.get('origin') != ORIGIN or req.headers.get('sec-fetch-site') == 'cross-site':
                return await json_response({'detail': 'Request origin is not allowed'}, 403)(scope, receive, send)
            return await self.app(scope, receive, send)
        if (method, path) in PUBLIC:
            return await self.app(scope, receive, send)
        user = self.store.current(req.cookies.get(COOKIE, ''), self.cfg)
        if not user:
            return await json_response({'detail': 'Sign in required', 'code': 'JC_AUTH_REQUIRED'}, 401)(scope, receive, send)
        if method not in ('GET', 'HEAD', 'OPTIONS') and req.headers.get('origin') != ORIGIN:
            return await json_response({'detail': 'Request origin is not allowed'}, 403)(scope, receive, send)
        if req.headers.get('sec-fetch-site') == 'cross-site':
            return await json_response({'detail': 'Cross-site request denied'}, 403)(scope, receive, send)
        if method == 'POST' and path in ('/auth/logout', '/auth/profile'):
            return await self.app(scope, receive, send)
        # Member traffic never activates the owner-only internal request context.
        if path.startswith('/member/'):
            if user['role'] != 'member' or user['workspace_ready']:
                return await json_response({'detail': 'This endpoint is for separate member workspaces'}, 403)(scope, receive, send)
            return await self.app(scope, receive, send)
        if not user['workspace_ready']:
            return await json_response({'detail': 'Private workspace is not provisioned', 'code': 'JC_WORKSPACE_PENDING'}, 403)(scope, receive, send)
        context = {'active': True, 'owner': user.get('role') == 'owner' and bool(user.get('workspace_ready')), 'outer_path': path, 'direct_report_case': _jc_report_case(method,path)}
        marker = INTERNAL.set(context)
        try:
            async def private_send(message):
                if message['type'] == 'http.response.start':
                    headers = [(key, val) for key, val in message.get('headers', []) if key.lower() not in (b'cache-control', b'pragma')]
                    message = dict(message, headers=headers + [(b'cache-control', b'no-store'), (b'pragma', b'no-cache')])
                await send(message)
            return await self.app(scope, receive, private_send)
        finally:
            context['active'] = False
            INTERNAL.reset(marker)


def install_google_auth(app, directory=None):
    directory = Path(directory) if directory else local_directory()
    # Fail startup rather than silently leave existing data accessible.
    cfg = config_from(directory)
    store = Store(directory)
    if any(getattr(route, 'path', '').startswith('/auth/') for route in app.routes):
        raise RuntimeError('Existing authentication routes conflict')
    account_service = _local_accounts.install_routes(app, store, cfg)
    _member_workspace.install_member_routes(app, store, cfg)
    # JC_HYBRID_OWNER_V1
    from backend.app.services.hybrid_answer import install_owner_chat
    from backend.app.services.hybrid_feedback import install_owner_feedback
    install_owner_chat(app)
    install_owner_feedback(app,store,cfg)

    @app.get('/auth/status', include_in_schema=False)
    def status(request: Request):
        user = store.current(request.cookies.get(COOKIE, ''), cfg)
        return json_response({'authenticated': bool(user), 'user': account_service.enrich(user), 'local_origin': ORIGIN, 'google_available': GOOGLE_AVAILABLE, 'workspace_isolation': 'member_databases', 'email_configured': account_service.mailer.ready()})

    @app.get('/auth/google/start', include_in_schema=False)
    def start():
        if not GOOGLE_AVAILABLE:return redirect('/?login_error=lan_google')
        state, nonce, verifier = store.state()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip('=')
        params = {'client_id': cfg['client_id'], 'redirect_uri': CALLBACK, 'response_type': 'code',
                  'scope': 'openid email profile', 'state': state, 'nonce': nonce,
                  'code_challenge': challenge, 'code_challenge_method': 'S256', 'prompt': 'select_account'}
        response = RedirectResponse('https://accounts.google.com/o/oauth2/v2/auth?' + urlencode(params), status_code=303,
                                    headers={'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer'})
        response.set_cookie(STATE_COOKIE, state, max_age=600, httponly=True, samesite='lax', path='/', secure=SECURE_COOKIE)
        return response

    @app.get('/auth/google/callback', include_in_schema=False)
    def callback(request: Request):
        if not GOOGLE_AVAILABLE:return redirect('/?login_error=lan_google')
        def fail(kind):
            response = redirect('/?login_error=' + kind)
            response.delete_cookie(STATE_COOKIE, path='/', httponly=True, samesite='lax', secure=SECURE_COOKIE)
            return response
        state = request.query_params.get('state', '')
        cookie = request.cookies.get(STATE_COOKIE, '')
        if not state or len(state) > 256 or not cookie or not hmac.compare_digest(state, cookie):
            return fail('state')
        flow = store.consume(state)
        if not flow:
            return fail('state')
        code = request.query_params.get('code', '')
        if request.query_params.get('error') or not code:
            return fail('cancelled')
        try:
            claims = exchange(code, flow, cfg)
            if not valid_claims(claims, flow, cfg):
                return fail('identity')
            if account_service.has_local_email(claims['email']):
                return fail('method')
            token = store.signin(claims, cfg, request.cookies.get(COOKIE, ''))
        except Exception as exc:
            # Never log OAuth authorization codes, tokens or provider response bodies.
            reason = str(exc).lower()
            category = (
                "Computer clock behind Google" if "too early" in reason
                else "Token expired" if "expired" in reason
                else "OAuth client audience mismatch" if "audience" in reason
                else type(exc).__name__
            )
            LOG.warning("Google sign-in failed: %s", category)
            return fail('provider')
        response = redirect('/')
        response.delete_cookie(STATE_COOKIE, path='/', httponly=True, samesite='lax', secure=SECURE_COOKIE)
        response.set_cookie(COOKIE, token, max_age=SESSION_SECONDS, httponly=True, samesite='lax', path='/', secure=SECURE_COOKIE)
        return response

    @app.post('/auth/logout', include_in_schema=False)
    def logout(request: Request):
        store.revoke(request.cookies.get(COOKIE, ''))
        response = json_response({'status': 'signed_out'})
        response.delete_cookie(COOKIE, path='/', httponly=True, samesite='lax', secure=SECURE_COOKIE)
        return response

    app.add_middleware(WorkspaceGate, store=store, cfg=cfg)
