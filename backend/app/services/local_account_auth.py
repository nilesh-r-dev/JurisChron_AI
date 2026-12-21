from html import escape as _escape_html
"""Email-verified local member accounts. Existing Google owner authorization is unchanged.
All delivery credentials live beside the local OAuth config, outside the project.
"""
import asyncio
import hashlib
import hmac
import json
import logging
import re
import secrets
import smtplib
import ssl
import threading
import time
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote

from fastapi import Request
from starlette.background import BackgroundTask
from starlette.responses import JSONResponse

from backend.app.services.network_config import PUBLIC_ORIGIN as ORIGIN, SECURE_COOKIE, GOOGLE_AVAILABLE
COOKIE = 'jc_google_session'
SESSION_SECONDS = 8 * 60 * 60
PUBLIC_ROUTES = {('POST', '/auth/local/' + action) for action in ('register', 'verify', 'login', 'forgot', 'reset')}
PROFESSIONS = {'student', 'lawyer', 'researcher', 'other'}
EMAIL_RX = re.compile(r'^[A-Za-z0-9.!#$%&\'*+/=?^_`{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}$')
HASH_LIMIT = threading.BoundedSemaphore(2)
DUMMY_SALT = secrets.token_bytes(16)
LOG = logging.getLogger(__name__)


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def response(data, status=200, background=None):
    return JSONResponse(data, status_code=status, background=background, headers={'Cache-Control': 'no-store', 'Pragma': 'no-cache'})


def error(message, status=400):
    return response({'detail': message}, status)


def normalized_email(value):
    if not isinstance(value, str): return ''
    value = value.strip().lower()
    return value if len(value) <= 254 and EMAIL_RX.fullmatch(value) and '..' not in value else ''


def profile_from(data):
    name = data.get('name')
    profession = data.get('profession')
    age = data.get('age')
    if not isinstance(name, str) or not 2 <= len(name.strip()) <= 100 or any(ord(c) < 32 for c in name):
        raise ValueError('Enter a name of 2–100 characters.')
    if not isinstance(profession, str) or profession not in PROFESSIONS:
        raise ValueError('Select your role.')
    if age is not None and (type(age) is not int or not 13 <= age <= 120):
        raise ValueError('Enter an age between 13 and 120, or leave it blank.')
    return {'name': name.strip(), 'profession': profession, 'age': age}


def strong_password(password):
    return isinstance(password, str) and 15 <= len(password) <= 128 and len(password.encode('utf-8')) <= 512


def password_hash(password, salt):
    # OWASP-listed scrypt settings: 32 MiB, p=3. Limit simultaneous work.
    with HASH_LIMIT:
        return hashlib.scrypt(password.encode('utf-8'), salt=salt, n=2**15, r=8, p=3, dklen=32, maxmem=64*1024*1024)


async def body(request):
    if request.headers.get('content-type', '').split(';')[0].strip() != 'application/json':
        raise ValueError('JSON request required.')
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 8192: raise ValueError('Request too large.')
    try: data = json.loads(raw)
    except (ValueError, UnicodeError): raise ValueError('Invalid request.')
    if not isinstance(data, dict): raise ValueError('Invalid request.')
    return data


class Mailer:
    def __init__(self, directory):
        self.path = Path(directory) / 'mail.json'

    def config(self):
        try:
            cfg = json.loads(self.path.read_text(encoding='utf-8-sig'))
            if not all(isinstance(cfg.get(k), str) and cfg[k] for k in ('host', 'username', 'password', 'sender')): return None
            if cfg.get('port') not in (465, 587) or not normalized_email(cfg['sender']): return None
            return cfg
        except (ValueError, OSError): return None

    def ready(self): return self.config() is not None

    def deliver(self, address, kind, token):
        cfg = self.config()
        if cfg is None: raise RuntimeError('Mail is not configured')
        action = 'verify' if kind == 'verify' else 'reset'
        url = ORIGIN + '/?auth_action=' + action + '#token=' + quote(token, safe='')
        msg = EmailMessage()
        msg['From'] = cfg['sender']; msg['To'] = address
        msg['Subject'] = 'JurisChron AI: verify your email' if action == 'verify' else 'JurisChron AI: reset your password'
        # JURISCHRON_VERIFICATION_CODE_FLOW_V1
        minutes = '30' if action == 'verify' else '20'
        task = 'verify your email and set your password' if action == 'verify' else 'reset your password'
        title = 'Verify and create account' if action == 'verify' else 'Reset your password'
        msg.set_content('JurisChron AI\n\nTo ' + task + ', return to JurisChron on the computer running the application. Paste this private single-use code into the verification or recovery form:\n\n' + token + '\n\nAlternatively open this complete link:\n' + url + '\n\nExpires in ' + minutes + ' minutes. Ignore this email if you did not request it. Never share the private code, link or password.')
        msg.add_alternative('<html><body style="font-family:Arial,sans-serif;background:#f1f5f9;margin:0;padding:24px"><div style="max-width:540px;margin:auto;padding:28px;background:white;border:1px solid #dbe4ed;border-radius:14px;color:#15283c"><h2 style="margin-top:0">JurisChron AI</h2><p>To ' + _escape_html(task) + ', copy this private single-use code into your JurisChron form on the computer running the app:</p><p style="background:#f1f5f9;border:1px solid #dae5f1;padding:14px;border-radius:8px;overflow-wrap:anywhere;font-family:monospace;font-size:14px">' + _escape_html(token) + '</p><p><a style="display:inline-block;background:#14283f;color:#fff;padding:12px 18px;text-decoration:none;border-radius:8px" href="' + _escape_html(url,quote=True) + '">' + _escape_html(title) + '</a></p><p>If the button does not open, use the code above in your app.</p><p style="font-size:13px;color:#52657a">Expires in ' + minutes + ' minutes. If you did not request this, ignore this email. Never share the private code, link or password.</p></div></body></html>', subtype='html')
        ctx = ssl.create_default_context()
        if cfg['port'] == 465:
            with smtplib.SMTP_SSL(cfg['host'], 465, timeout=20, context=ctx) as smtp:
                smtp.login(cfg['username'], cfg['password'], initial_response_ok=False); smtp.send_message(msg)
        else:
            with smtplib.SMTP(cfg['host'], 587, timeout=20) as smtp:
                smtp.ehlo(); smtp.starttls(context=ctx); smtp.ehlo()
                smtp.login(cfg['username'], cfg['password'], initial_response_ok=False); smtp.send_message(msg)


class Accounts:
    def __init__(self, store, cfg):
        self.store, self.cfg = store, cfg
        self.mailer = Mailer(store.directory)
        with store.connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS jc_local_credentials (sub TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE, salt BLOB NOT NULL, secret_hash BLOB NOT NULL, updated INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS jc_account_profiles (sub TEXT PRIMARY KEY, name TEXT NOT NULL, age INTEGER, profession TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS jc_mail_tokens (token_hash TEXT PRIMARY KEY, purpose TEXT NOT NULL, email TEXT NOT NULL, sub TEXT, profile TEXT, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS jc_auth_limits (key TEXT PRIMARY KEY, count INTEGER NOT NULL, expires INTEGER NOT NULL);''')

    def enrich(self, user):
        if not user: return None
        with self.store.connect() as c:
            row = c.execute('SELECT name,age,profession FROM jc_account_profiles WHERE sub=?', (user['id'],)).fetchone()
            local = c.execute('SELECT 1 FROM jc_local_credentials WHERE sub=?', (user['id'],)).fetchone()
        return dict(user, name=row['name'] if row else user['name'], profile=dict(row) if row else None, auth_method='password' if local else 'google', member_workspace_ready=user['role']=='member' and not user['workspace_ready'])

    def limit(self, action, key, personal=5, total=60):
        now = int(time.time()); expires = now + 900
        keys = [(digest(action + ':' + key), personal), ('global:' + action, total)]
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('DELETE FROM jc_auth_limits WHERE expires <= ?', (now,))
            for k, limit in keys:
                row = c.execute('SELECT count FROM jc_auth_limits WHERE key=?', (k,)).fetchone()
                if row and row['count'] >= limit: return False
            for k, _ in keys:
                c.execute('INSERT INTO jc_auth_limits VALUES (?,1,?) ON CONFLICT(key) DO UPDATE SET count=count+1', (k, expires))
        return True

    def issue(self, kind, email, profile=None):
        token = secrets.token_urlsafe(32); now = int(time.time())
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            c.execute('DELETE FROM jc_mail_tokens WHERE expires <= ?', (now,))
            existing = c.execute('SELECT sub FROM jc_local_credentials WHERE email=?', (email,)).fetchone()
            if kind == 'verify':
                # Never attach a local credential to an existing Google identity or the owner.
                if existing or email == self.cfg['owner_email'] or c.execute('SELECT 1 FROM accounts WHERE email=?', (email,)).fetchone(): return None
                sub = None
            else:
                if not existing: return None
                sub = existing['sub']
            c.execute('INSERT INTO jc_mail_tokens VALUES (?,?,?,?,?,?)', (digest(token), kind, email, sub, json.dumps(profile) if profile else None, now + (1800 if kind=='verify' else 1200)))
        return token

    def send(self, email, kind, profile=None):
        token = self.issue(kind, email, profile)
        if not token: return
        try: self.mailer.deliver(email, kind, token)
        except Exception as exc:
            with self.store.connect() as c: c.execute('DELETE FROM jc_mail_tokens WHERE token_hash=?', (digest(token),))
            LOG.warning('JurisChron account email delivery failed: %s', type(exc).__name__)

    def complete(self, purpose, token, password):
        th = digest(token); now = int(time.time())
        # Check first, hash outside DB lock, then check again in the transaction.
        with self.store.connect() as c:
            row = c.execute('SELECT * FROM jc_mail_tokens WHERE token_hash=? AND purpose=? AND expires>?', (th, purpose, now)).fetchone()
        if not row: return False
        salt = secrets.token_bytes(16); hashed = password_hash(password, salt)
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            row = c.execute('SELECT * FROM jc_mail_tokens WHERE token_hash=? AND purpose=? AND expires>?', (th, purpose, int(time.time()))).fetchone()
            if not row: return False
            if purpose == 'verify':
                if row['email'] == self.cfg['owner_email'] or c.execute('SELECT 1 FROM accounts WHERE email=?', (row['email'],)).fetchone(): return False
                sub = 'local:' + secrets.token_urlsafe(24)
                profile = json.loads(row['profile'])
                c.execute('INSERT INTO accounts(sub,email,name,created) VALUES (?,?,?,?)', (sub,row['email'],profile['name'],now))
                c.execute('INSERT INTO jc_local_credentials VALUES (?,?,?,?,?)', (sub,row['email'],salt,hashed,now))
                c.execute('INSERT INTO jc_account_profiles VALUES (?,?,?,?)', (sub,profile['name'],profile['age'],profile['profession']))
            else:
                sub = row['sub']
                changed = c.execute('UPDATE jc_local_credentials SET salt=?,secret_hash=?,updated=? WHERE sub=? AND email=?', (salt,hashed,now,sub,row['email'])).rowcount
                if changed != 1: return False
                c.execute('DELETE FROM sessions WHERE sub=?', (sub,))
            c.execute('DELETE FROM jc_mail_tokens WHERE email=? AND purpose=?', (row['email'],purpose))
        return True

    def login(self, email, password, old_token):
        with self.store.connect() as c:
            row = c.execute('SELECT * FROM jc_local_credentials WHERE email=?', (email,)).fetchone()
        hashed = password_hash(password, row['salt'] if row else DUMMY_SALT)
        if not row or not hmac.compare_digest(hashed, row['secret_hash']): return None
        token = secrets.token_urlsafe(48); now = int(time.time())
        with self.store.connect() as c:
            c.execute('BEGIN IMMEDIATE')
            # A reset may have occurred while hashing. Check the current credential again.
            latest = c.execute('SELECT secret_hash FROM jc_local_credentials WHERE sub=?', (row['sub'],)).fetchone()
            if not latest or not hmac.compare_digest(hashed, latest['secret_hash']): return None
            c.execute('DELETE FROM sessions WHERE expires<=? OR token_hash=?', (now,digest(old_token)))
            c.execute('INSERT INTO sessions VALUES (?,?,?)', (digest(token),row['sub'],now+SESSION_SECONDS))
        return token

    def has_local_email(self, email):
        with self.store.connect() as c:
            return c.execute('SELECT 1 FROM jc_local_credentials WHERE email=?', (email.strip().lower(),)).fetchone() is not None

    def update_profile(self, sub, profile):
        with self.store.connect() as c:
            c.execute('INSERT INTO jc_account_profiles VALUES (?,?,?,?) ON CONFLICT(sub) DO UPDATE SET name=excluded.name, age=excluded.age, profession=excluded.profession', (sub,profile['name'],profile['age'],profile['profession']))


def install_routes(app, store, cfg):
    service = Accounts(store, cfg)

    @app.post('/auth/local/register', include_in_schema=False)
    async def register(request: Request):
        try: data = await body(request); profile = profile_from(data)
        except ValueError as exc: return error(str(exc))
        email = normalized_email(data.get('email'))
        if not email: return error('Enter a valid email address.')
        if not service.mailer.ready(): return error('Email delivery is not configured. Google sign-in is still available.',503)
        if not service.limit('register',email,3,30): return error('Too many requests. Please try again later.',429)
        return response({'status':'accepted','message':'If this address is eligible, a verification email will arrive. Existing Google users should continue with Google.'}, background=BackgroundTask(service.send,email,'verify',profile))

    @app.post('/auth/local/forgot', include_in_schema=False)
    async def forgot(request: Request):
        try: data = await body(request)
        except ValueError as exc: return error(str(exc))
        email = normalized_email(data.get('email'))
        if not email: return error('Enter a valid email address.')
        if not service.mailer.ready(): return error('Email delivery is not configured.',503)
        if not service.limit('forgot',email,3,30): return error('Too many requests. Please try again later.',429)
        return response({'status':'accepted','message':'If a verified password account exists, a reset email will arrive. Google users recover their Google account through Google.'},background=BackgroundTask(service.send,email,'reset'))

    async def complete(request, purpose):
        try: data = await body(request)
        except ValueError as exc: return error(str(exc))
        token, password = data.get('token'), data.get('password')
        if not isinstance(token,str) or not 30 <= len(token) <= 200 or not token.isascii(): return error('Invalid or expired email link.')
        if not strong_password(password): return error('Use a password of 15–128 characters.')
        if not service.limit(purpose,digest(token),5,40): return error('Too many requests. Please try again later.',429)
        if not await asyncio.to_thread(service.complete,purpose,token,password): return error('Invalid or expired email link. Request a new one.')
        return response({'status':'ok','message':'Your email is verified. You can sign in.' if purpose=='verify' else 'Password changed. Sign in with your new password.'})

    @app.post('/auth/local/verify', include_in_schema=False)
    async def verify(request: Request): return await complete(request,'verify')

    @app.post('/auth/local/reset', include_in_schema=False)
    async def reset(request: Request): return await complete(request,'reset')

    @app.post('/auth/local/login', include_in_schema=False)
    async def login(request: Request):
        try: data = await body(request)
        except ValueError as exc: return error(str(exc))
        email, password = normalized_email(data.get('email')), data.get('password')
        if not email or not isinstance(password,str) or not 1 <= len(password) <= 128 or len(password.encode('utf-8')) > 512: return error('Invalid email or password.',401)
        if not service.limit('login',email,6,60): return error('Too many sign-in attempts. Try again later.',429)
        token = await asyncio.to_thread(service.login,email,password,request.cookies.get(COOKIE,''))
        if not token: return error('Invalid email or password.',401)
        result = response({'status':'ok'})
        result.set_cookie(COOKIE,token,max_age=SESSION_SECONDS,httponly=True,samesite='lax',path='/', secure=SECURE_COOKIE)
        return result

    @app.post('/auth/profile',include_in_schema=False)
    async def profile(request: Request):
        user = store.current(request.cookies.get(COOKIE,''),cfg)
        if not user: return error('Sign in required.',401)
        try: data = await body(request); updated = profile_from(data)
        except ValueError as exc: return error(str(exc))
        service.update_profile(user['id'],updated)
        return response({'status':'ok','user':service.enrich(user)})

    return service
