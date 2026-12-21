"""Owner feedback on saved turns. No member records or training writes."""
import hashlib,json,os,sqlite3
from contextlib import closing
from datetime import datetime,timezone
from pathlib import Path
from uuid import UUID
from fastapi import Request,HTTPException
from starlette.responses import JSONResponse
from backend.app.services import member_workspace as m

def db_path():
    return Path(os.environ.get('LOCALAPPDATA') or Path.home())/'JurisChron_AI'/'chat_sessions.db'
def connection():
    p=db_path()
    if not p.is_file():raise HTTPException(503,'Owner chat database is unavailable.')
    c=sqlite3.connect(p.resolve().as_uri()+'?mode=rw',uri=True,timeout=3)
    c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');return c

def turn(c,sid,index):
    try:sid=str(UUID(str(sid)))
    except (ValueError,TypeError):raise HTTPException(400,'Invalid conversation ID.')
    if not isinstance(index,int) or isinstance(index,bool) or not 0<=index<10000:raise HTTPException(400,'Invalid message index.')
    row=c.execute('SELECT id,question,response_json FROM chat_turns WHERE session_id=? ORDER BY id LIMIT 1 OFFSET ?',(sid,index)).fetchone()
    if not row:raise HTTPException(404,'Saved answer not found. Reopen the conversation.')
    try:answer=str(json.loads(row['response_json']).get('answer',''))
    except (ValueError,AttributeError):raise HTTPException(409,'Saved answer is unreadable.')
    return row,answer

def fingerprint(row,answer):
    return hashlib.sha256(json.dumps([row["id"],row["question"],answer],ensure_ascii=False).encode("utf-8")).hexdigest()

def table(c):
    c.execute("""CREATE TABLE IF NOT EXISTS jurischron_feedback(
        turn_id INTEGER PRIMARY KEY REFERENCES chat_turns(id) ON DELETE CASCADE,
        rating INTEGER NOT NULL CHECK(rating IN (-1,1)),comment TEXT NOT NULL,
        correction TEXT NOT NULL,audit TEXT NOT NULL,status TEXT NOT NULL,updated_at TEXT NOT NULL)""")
def install_owner_feedback(app,store,cfg):
    def owner(req):
        user=store.current(req.cookies.get('jc_google_session',''),cfg)
        if not user:raise HTTPException(401,'Sign in required.')
        if user.get('role')!='owner' or not user.get('workspace_ready'):raise HTTPException(403,'Owner only.')
    def private(data):return JSONResponse(data,headers={'Cache-Control':'no-store'})
    @app.get('/chat/hybrid-feedback/{session_id}/{index}',include_in_schema=False)
    def get_feedback(session_id:str,index:int,request:Request):
        owner(request)
        try:
            with closing(connection()) as c:
                row,answer=turn(c,session_id,index)
                f=None
                if c.execute("SELECT 1 FROM sqlite_master WHERE name='jurischron_feedback' AND type='table'").fetchone():
                    f=c.execute('SELECT rating,comment,correction,status FROM jurischron_feedback WHERE turn_id=?',(row['id'],)).fetchone()
                return private({'turn_id':row['id'],'question':row['question'],'answer':answer,'fingerprint':fingerprint(row,answer),'rating':('up' if f['rating']==1 else 'down') if f else None,'comment':f['comment'] if f else '', 'correction':f['correction'] if f else ''})
        except sqlite3.Error:raise HTTPException(503,'Owner feedback database could not be read.')
    @app.post('/chat/hybrid-feedback',include_in_schema=False)
    async def set_feedback(request:Request):
        owner(request);d=await m.read_json(request)
        rating=d.get('rating');comment=d.get('comment','');correction=d.get('correction','')
        if rating not in ('up','down') or not isinstance(comment,str) or not isinstance(correction,str) or len(comment)>1000 or len(correction)>1000:raise HTTPException(400,'Invalid feedback.')
        try:
            with closing(connection()) as c:
                with c:
                    row,answer=turn(c,d.get('session_id'),d.get('index'))
                    if row['id']!=d.get('turn_id') or fingerprint(row,answer)!=d.get('fingerprint'):
                        raise HTTPException(409,'The saved message changed. Reopen the conversation.')
                    table(c)
                    c.execute("""INSERT INTO jurischron_feedback(turn_id,rating,comment,correction,audit,status,updated_at) VALUES(?,?,?,?,?,?,?)
                        ON CONFLICT(turn_id) DO UPDATE SET rating=excluded.rating,comment=excluded.comment,correction=excluded.correction,audit=excluded.audit,status=excluded.status,updated_at=excluded.updated_at""",
                        (row['id'],1 if rating=='up' else -1,comment.strip(),correction.strip(),'Feedback recorded; not automatically verified or approved.','recorded' if rating=='up' else 'pending',datetime.now(timezone.utc).isoformat()))
            return private({'status':'saved','rating':rating})
        except sqlite3.Error:raise HTTPException(503,'Owner feedback could not be saved. No learning material was changed.')
