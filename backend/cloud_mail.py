"""Server-only, idempotent security emails after a verified new sign-in.
Do not log credentials, recipients, or provider response bodies.
"""
import json
import logging
import os
import re
from urllib.request import Request, build_opener
from fastapi import APIRouter, Depends, HTTPException
from backend.cloud_auth import verified_identity, clean_response, NoRedirect
from backend.cloud_retrieval import verified_session_id
from backend.cloud_schema import connect_database

router=APIRouter(prefix='/api/auth')
LOG=logging.getLogger('jurischron.mail')
URL='https://api.brevo.com/v3/smtp/email'
LOCK=536198250
EMAIL=re.compile(r'[^\s@<>]+@[^\s@<>]+\.[^\s@<>]+')

def config():
    # Both values are server-only Render environment variables. Provider sends
    # only via its verified sender; never accept a caller-provided sender.
    key=os.getenv('JC_MAIL_API_KEY','').strip()
    sender=os.getenv('JC_MAIL_FROM_EMAIL','').strip()
    if not key or len(key)>512 or not EMAIL.fullmatch(sender) or len(sender)>254:
        return None
    return key,sender

def reserve(uid,sid,email):
    with connect_database() as conn:
        with conn.cursor() as c:
            c.execute("SET LOCAL statement_timeout='5s'")
            c.execute("SET LOCAL lock_timeout='3s'")
            c.execute("SELECT pg_advisory_xact_lock(%s)",(LOCK,))
            # Check the authenticated session is NEW and active, not a refresh
            # or arbitrarily supplied session/email. Only its real user receives mail.
            c.execute("""SELECT 1 FROM auth.sessions s JOIN auth.users u ON s.user_id=u.id
                WHERE s.id=%s AND s.user_id=%s AND u.email=%s AND u.email_confirmed_at IS NOT NULL
                AND s.created_at>now()-interval '15 minutes'
                AND (s.not_after IS NULL OR s.not_after>now())""",(sid,uid,email))
            if not c.fetchone():return False
            c.execute("DELETE FROM jc_cloud.login_notices WHERE created_at<now()-interval '7 days'")
            c.execute("""SELECT count(*) FILTER(WHERE user_id=%s AND created_at>now()-interval '1 hour'),
                 count(*) FILTER(WHERE user_id=%s),count(*) FROM jc_cloud.login_notices
                 WHERE created_at>now()-interval '24 hours'""",(uid,uid))
            hour,day,total=c.fetchone()
            # Reserve capacity for password reset/registration emails too.
            if hour>=5 or day>=20 or total>=200:return False
            c.execute("""INSERT INTO jc_cloud.login_notices(session_id,user_id)
                VALUES(%s,%s) ON CONFLICT(session_id) DO NOTHING RETURNING session_id""",(sid,uid))
            return c.fetchone() is not None

def update_result(uid,sid,sent):
    with connect_database() as conn:
        with conn.cursor() as c:
            c.execute("SET LOCAL statement_timeout='5s'")
            c.execute("UPDATE jc_cloud.login_notices SET status=%s WHERE session_id=%s AND user_id=%s AND status='reserved'",('sent' if sent else 'failed',sid,uid))

def send_notice(email,cfg):
    key,sender=cfg
    if not EMAIL.fullmatch(email) or len(email)>254:return False
    content='''<div style="font-family:Arial,sans-serif;max-width:520px;margin:auto;padding:28px;color:#173044;border:1px solid #dbe8ec;border-radius:14px">
    <div style="font-size:20px;font-weight:bold;color:#183d52">JurisChron AI</div>
    <h2 style="margin-top:26px">Successful sign-in</h2>
    <p>A new sign-in to your JurisChron AI account was completed successfully.</p>
    <p>If this was you, no further action is needed. If you did not sign in, review your account security and change your password.</p>
    <p><a style="color:#176b91" href="https://jurischron-ai.vercel.app/">Open your JurisChron workspace</a></p>
    <p style="font-size:13px;color:#526979">This is an automated account security notification. Never share your password or recovery code.</p></div>'''
    data={'sender':{'name':'JurisChron AI','email':sender},'to':[{'email':email}],
          'subject':'JurisChron AI — Successful sign-in','htmlContent':content,
          'textContent':'A new sign-in to your JurisChron AI account was completed successfully. If this was not you, review your account security at https://jurischron-ai.vercel.app/. Never share your password or recovery code.'}
    req=Request(URL,data=json.dumps(data).encode(),headers={'api-key':key,'Content-Type':'application/json','Accept':'application/json'},method='POST')
    try:
        with build_opener(NoRedirect()).open(req,timeout=9) as res:
            return res.status==201
    except Exception:
        # No raw provider errors: may contain addresses or secrets.
        LOG.warning('Login email delivery request failed')
        return False

@router.post('/login-notice')
def login_notice(identity=Depends(verified_identity)):
    token,uid,email=identity
    sid=verified_session_id(token,uid)
    cfg=config()
    if not cfg:return clean_response({'status':'not_configured'})
    try:
        if not reserve(uid,sid,email):return clean_response({'status':'skipped'})
        sent=send_notice(email,cfg)
        update_result(uid,sid,sent)
        return clean_response({'status':'accepted' if sent else 'delivery_failed'})
    except Exception:
        LOG.warning('Login notice service failed safely')
        return clean_response({'status':'unavailable'})
