"""Bounded, owner-reviewed import of permitted public HTTPS pages and text PDFs.
No network calls during normal chat. No model weights or private case stores touched.
"""
import hashlib
import http.client
import io
import ipaddress
import json
import re
import socket
import ssl
import sqlite3
import threading
import time
import uuid
from collections import deque
from html.parser import HTMLParser
from urllib.parse import urlsplit, urlunsplit, urljoin, parse_qsl, quote
from urllib.robotparser import RobotFileParser
from fastapi import HTTPException
from pydantic import BaseModel, Field
from backend.app.services.learning_studio import chunks, now

AGENT = "JurisChronKnowledge"
MAX_BYTES = 12 * 1024 * 1024
LOCK = threading.Lock()
SENSITIVE = re.compile(r"(?:token|password|passwd|secret|session|signature|credential|api.?key|authorization|access.?key|^auth$|^code$)", re.I)
SKIP = re.compile(r"(?:^|/)(?:login|logout|signin|signout|register|account|admin|cart|checkout|search|captcha|auth)(?:/|$)", re.I)

def validate_url(value):
    if not isinstance(value,str) or len(value)>1800 or any(ord(c)<33 or ord(c)==127 for c in value) or "\\" in value:
        raise ValueError("Enter a complete public HTTPS website URL.")
    try:
        p=urlsplit(value)
        h=(p.hostname or "").encode("idna").decode("ascii").lower().rstrip(".")
        if p.scheme.lower()!="https" or not h or "." not in h or p.username or p.password or p.port not in (None,443):
            raise ValueError
        if not re.fullmatch(r"[a-z0-9.-]+",h) or h.endswith((".local",".localhost",".internal",".onion",".test")) or SKIP.search(p.path):
            raise ValueError
        try: ipaddress.ip_address(h)
        except ValueError: pass
        else: raise ValueError
        if any(SENSITIVE.search(k) for k,v in parse_qsl(p.query,keep_blank_values=True)):
            raise ValueError
        return urlunsplit(("https",h,quote(p.path or "/",safe="/%:@!$&'()*+,;=-._~"),quote(p.query,safe="%&=+;:@!$'()*,-._~/?"),""))
    except (ValueError,UnicodeError):
        raise ValueError("Only public HTTPS pages with no login, credentials, private host, or sensitive URL parameters are supported.")

def public_addresses(host):
    records=socket.getaddrinfo(host,443,type=socket.SOCK_STREAM,proto=socket.IPPROTO_TCP)
    ips=list(dict.fromkeys(r[4][0] for r in records))
    if not ips:raise ValueError("Website DNS did not return an address.")
    for raw in ips:
        ip=ipaddress.ip_address(raw)
        # Reject mixed public/private DNS answers, non-global and transition addresses.
        if not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback or ip.is_link_local or ip.is_private or (ip.version==6 and (ip.ipv4_mapped or ip.sixtofour or ip.teredo)):
            raise ValueError("Website resolves to a blocked network address.")
    return ips

class PinnedHTTPS(http.client.HTTPSConnection):
    def __init__(self,host,ip,timeout):
        super().__init__(host,443,timeout=timeout,context=ssl.create_default_context())
        self.ip=ip
    def connect(self):
        sock=socket.create_connection((self.ip,443),self.timeout)
        try:self.sock=self._context.wrap_socket(sock,server_hostname=self.host)
        except BaseException:sock.close();raise

def fetch(url,host,deadline,limit=MAX_BYTES,robots=None):
    """Manually validate redirects, pin verified public DNS, send no cookies or secrets."""
    for hop in range(4):
        url=validate_url(url);p=urlsplit(url)
        if p.hostname!=host:raise ValueError("External redirect skipped. Import its public URL separately.")
        if robots is not None and not robots.can_fetch(AGENT,url):raise ValueError("Blocked by robots.txt.")
        remaining=deadline-time.monotonic()
        if remaining<=0:raise ValueError("Import time limit reached.")
        ip=public_addresses(host)[0]
        conn=PinnedHTTPS(host,ip,min(12,remaining))
        try:
            conn.request("GET",p.path+("?" + p.query if p.query else ""),headers={"User-Agent":AGENT+"/1.0","Accept":"text/html,text/plain,application/pdf,*/*;q=0.1","Accept-Encoding":"identity","Connection":"close"})
            res=conn.getresponse()
            if res.status in (301,302,303,307,308):
                location=res.getheader("Location")
                if not location:raise ValueError("Invalid redirect.")
                url=urljoin(url,location);continue
            typ=res.getheader("Content-Type","").split(";",1)[0].lower().strip()
            if res.status in (404,410):return url,res.status,typ,b""
            if res.status!=200:raise ValueError("Website returned HTTP "+str(res.status)+".")
            if res.getheader("Content-Encoding","identity").lower() not in ("","identity"):
                raise ValueError("Compressed response declined; upload a local copy.")
            length=res.getheader("Content-Length")
            if length and int(length)>limit:raise ValueError("Website file exceeds import limit.")
            data=bytearray()
            while True:
                if time.monotonic()>deadline:raise ValueError("Import time limit reached.")
                block=res.read(min(65536,limit+1-len(data)))
                if not block:break
                data.extend(block)
                if len(data)>limit:raise ValueError("Website file exceeds import limit.")
            return url,res.status,typ,bytes(data)
        finally:conn.close()
    raise ValueError("Too many redirects.")

class Page(HTMLParser):
    hidden={"script","style","noscript","template","svg","nav","footer","header","aside","form","iframe","object"}
    blocks={"p","div","article","section","h1","h2","h3","h4","li","tr","br","main","blockquote"}
    def __init__(self):
        super().__init__(convert_charrefs=True);self.parts=[];self.links=[];self.title=[];self.skip=[];self.in_title=False
    def handle_starttag(self,tag,attrs):
        if tag in self.hidden:self.skip.append(tag)
        if self.skip:return
        if tag=="title":self.in_title=True
        if tag in self.blocks:self.parts.append("\n")
        if tag=="a" and len(self.links)<600:
            link=dict(attrs).get("href")
            if link:self.links.append(link)
    def handle_endtag(self,tag):
        if self.skip:
            if tag==self.skip[-1]:self.skip.pop()
            return
        if tag=="title":self.in_title=False
        if tag in self.blocks:self.parts.append("\n")
    def handle_data(self,data):
        if self.skip:return
        if self.in_title:self.title.append(data)
        else:self.parts.append(data+" ")

def extract(url,typ,data):
    if data.startswith(b"%PDF-") or typ=="application/pdf":
        from pypdf import PdfReader
        reader=PdfReader(io.BytesIO(data))
        if reader.is_encrypted or len(reader.pages)>250:raise ValueError("Encrypted PDF or more than 250 pages; upload a supported copy.")
        records=[];warnings=[];total=0
        for i,page in enumerate(reader.pages,1):
            body=page.extract_text() or ""
            total+=len(body)
            if total>1_500_000:raise ValueError("Extracted PDF is too large.")
            if len(body.strip())>=25:records.append(("PDF page "+str(i),body))
            else:warnings.append("Page "+str(i)+" has no readable text.")
        if not records:raise ValueError("No readable PDF text. Download and use the normal OCR document upload.")
        title=next((line.strip() for line in records[0][1].splitlines() if len(line.strip())>=12),"PDF document")
        return title[:180],records,[],warnings
    if typ not in ("text/html","application/xhtml+xml","text/plain"):raise ValueError("Only readable HTML, plain text and PDF are supported.")
    if len(data)>2_000_000:raise ValueError("Webpage is too large.")
    raw=data.decode("utf-8-sig",errors="replace")
    if raw.count("\ufffd")>max(10,len(raw)//100):raise ValueError("Page is not readable UTF-8.")
    if typ=="text/plain": title="Text reference";body=raw;links=[]
    else:
        parser=Page();parser.feed(raw);title=" ".join(" ".join(parser.title).split()) or urlsplit(url).hostname
        body="\n".join(" ".join(x.split()) for x in "".join(parser.parts).splitlines() if x.strip());links=parser.links
    if len(body.strip())<100:raise ValueError("Not enough readable text; JavaScript or a sign-in may be required.")
    if len(body)>250_000:raise ValueError("Page text is too large.")
    return title[:180],[("Webpage",body)],links,[]

def official(url):
    h=urlsplit(url).hostname or ""
    return h.endswith((".gov.in",".nic.in")) or h=="sci.gov.in"

def save_draft(studio,url,title,records,warnings):
    # Same URL + same text is a duplicate. A changed version stays a new draft.
    digest=hashlib.sha256(("web-v1\0"+url+"\0"+json.dumps(records,ensure_ascii=False)).encode()).hexdigest()
    timestamp=now();ident=str(uuid.uuid4());parts=[(loc,part) for loc,body in records for part in chunks(body)]
    if not parts:raise ValueError("No readable passages.")
    filename=("Web: "+title)[:240]
    with studio.connection() as c:
        c.execute("CREATE TABLE IF NOT EXISTS ls_web_sources(document_id TEXT PRIMARY KEY, url TEXT NOT NULL, fetched_at TEXT NOT NULL, official INTEGER NOT NULL, FOREIGN KEY(document_id) REFERENCES ls_documents(id) ON DELETE CASCADE)")
        c.execute("BEGIN IMMEDIATE") if not c.in_transaction else None
        found=c.execute("SELECT d.id FROM ls_documents d JOIN ls_web_sources w ON w.document_id=d.id WHERE d.sha256=?",(digest,)).fetchone()
        if found:return {"id":found[0],"duplicate":True,"url":url,"title":title}
        old=c.execute("SELECT COUNT(*) FROM ls_web_sources WHERE url=?",(url,)).fetchone()[0]
        note=["Website: "+url,"Retrieved: "+timestamp,"Imported reference; confirm accuracy, permissions and applicable law before publishing."]+warnings
        if old:note.append("Updated version: review and return outdated versions to private status.")
        c.execute("INSERT INTO ls_documents VALUES(?,?,?,?,?,?,?)",(ident,filename,digest,"draft","\n".join(note),timestamp,timestamp))
        c.executemany("INSERT INTO ls_passages(document_id,location,text) VALUES(?,?,?)",[(ident,loc+" | "+url,part) for loc,part in parts])
        c.execute("INSERT INTO ls_web_sources VALUES(?,?,?,?)",(ident,url,timestamp,int(official(url))))
        studio.audit(c,ident,"document","web_import")
    return {"id":ident,"duplicate":False,"url":url,"title":title,"passages":len(parts),"warnings":warnings}

def import_site(studio,value,maximum):
    seed=validate_url(value);host=urlsplit(seed).hostname;deadline=time.monotonic()+80
    u,status,typ,data=fetch("https://"+host+"/robots.txt",host,deadline,256*1024)
    robots=RobotFileParser()
    if status==200:
        if typ not in ("text/plain",""):raise ValueError("Could not read robots.txt safely.")
        robots.parse(data.decode("utf-8",errors="replace").splitlines())
    else:robots.allow_all=True
    wait=max(1,float(robots.crawl_delay(AGENT) or 1))
    rate=robots.request_rate(AGENT)
    if rate and rate.requests>0:wait=max(wait,rate.seconds/rate.requests)
    if wait>20:raise ValueError("Website crawl delay is too long for this importer.")
    queue=deque([(seed,0)]);seen=set();items=[];skipped=[];attempts=0
    while queue and attempts<maximum and time.monotonic()<deadline:
        link,depth=queue.popleft()
        if link in seen:continue
        seen.add(link);attempts+=1
        if not robots.can_fetch(AGENT,link):
            skipped.append({"url":link,"reason":"Blocked by robots.txt"});continue
        if attempts>1:time.sleep(wait)
        try:
            final,status,typ,data=fetch(link,host,deadline,robots=robots)
            if not robots.can_fetch(AGENT,final):raise ValueError("Redirect destination blocked by robots.txt.")
            if status!=200:raise ValueError("Page not found.")
            title,records,links,warnings=extract(final,typ,data)
            items.append(save_draft(studio,final,title,records,warnings))
            if depth<1:
                candidates=[]
                for href in links:
                    try:dst=validate_url(urljoin(final,href))
                    except ValueError:continue
                    if urlsplit(dst).hostname==host and dst not in seen and dst!=final and dst not in candidates:candidates.append(dst)
                candidates.sort(key=lambda x:0 if ".pdf" in x.lower() else 1)
                queue.extend((dst,depth+1) for dst in candidates[:30])
        except Exception as e:
            skipped.append({"url":link,"reason":str(e)[:240] if isinstance(e,ValueError) else "Connection or extraction failed ("+type(e).__name__+")."})
    return {"items":items,"skipped":skipped,"saved":sum(not x["duplicate"] for x in items),"duplicates":sum(x["duplicate"] for x in items),"max_pages":maximum}

class ImportRequest(BaseModel):
    url:str=Field(min_length=8,max_length=1800)
    max_pages:int=Field(default=4,ge=1,le=6)
    permission:bool=False

def register(router,studio):
    @router.post("/website-import",include_in_schema=False)
    def import_website(req:ImportRequest):
        if not req.permission:raise HTTPException(400,"Confirm you may store and share the source material.")
        if not LOCK.acquire(blocking=False):raise HTTPException(409,"A website import is already running.")
        try:
            return import_site(studio,req.url,req.max_pages)
        except ValueError as e:raise HTTPException(400,str(e)[:240])
        except Exception:raise HTTPException(502,"Website connection or extraction failed. Try an official direct PDF link or normal upload.")
        finally:LOCK.release()

def search_published(shared,q,legal=False):
    words=[w for w in shared.terms(q) if w not in {"india","indian","main","give","so","please","information","want","know","use","punishment","court","police","act","section"}]
    if len(words)<2:return []
    try:
        with shared.ro(shared.learning_path()) as c:
            if c is None:return []
            rows=c.execute("""SELECT d.id,d.filename,w.url,w.fetched_at,p.location,p.text
              FROM ls_passages p JOIN ls_documents d ON p.document_id=d.id
              JOIN ls_web_sources w ON w.document_id=d.id
              WHERE ls_passages MATCH ? AND d.state='published' AND (?=0 OR w.official=1)
              AND NOT EXISTS (SELECT 1 FROM ls_web_sources latest JOIN ls_documents newer ON newer.id=latest.document_id
              WHERE latest.url=w.url AND newer.state='published' AND latest.fetched_at>w.fetched_at)
              ORDER BY bm25(ls_passages) LIMIT 35""",(shared.fts(words),int(legal))).fetchall()
            scored=[]
            for row in rows:
                low=(row["text"]+" "+row["filename"]).casefold()
                hits=sum(bool(re.search(r"(?<!\w)"+re.escape(w)+r"(?!\w)",low)) for w in words)
                if hits<max(2,(len(words)+1)//2):continue
                source=shared.source("published_learning",row["id"],row["filename"],0,row["text"],source_reference=row["location"],retrieved_at=row["fetched_at"])
                source["source_url"]=row["url"] # Stored, validated HTTPS URL; no network call.
                scored.append((hits,source))
            scored.sort(key=lambda pair:-pair[0])
            return [s for _,s in scored[:4]]
    except (OSError, sqlite3.Error):return []
