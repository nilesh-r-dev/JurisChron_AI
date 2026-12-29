"""Token-authenticated cloud profile routes. No admin/service-role key is used."""
import json
import os
import re
from typing import Literal
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, HTTPRedirectHandler
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Request as WebRequest
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

router=APIRouter(prefix='/api/auth')
PROJECT_URL='https://loxpzgmgbuigwgkmpatx.supabase.co'


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):
        return None


def config():
    # Require a publishable key, never a service-role or secret key.
    key=os.environ.get('JC_SUPABASE_PUBLISHABLE_KEY','').strip()
    if not re.fullmatch(r'sb_publishable_[A-Za-z0-9_-]{10,250}',key):
        return None
    return key


def clean_response(data,status=200):
    return JSONResponse(data,status_code=status,headers={'Cache-Control':'no-store'})


def upstream(path,token,body=None):
    key=config()
    if not key:
        raise HTTPException(503,'Cloud authentication is not configured')
    headers={'apikey':key,'Authorization':'Bearer '+token,'Accept':'application/json'}
    req=Request(PROJECT_URL+path,headers=headers,method='GET' if body is None else 'POST')
    if body is not None:
        req.add_header('Content-Type','application/json')
        req.data=json.dumps(body,separators=(',',':')).encode('utf-8')
    try:
        with build_opener(NoRedirect()).open(req,timeout=12) as res:
            raw=res.read(262145)
            if len(raw)>262144: raise ValueError('Unexpected auth response')
            return json.loads(raw)
    except HTTPError as exc:
        if path.startswith('/rest/v1/rpc/'):
            try:
                payload=json.loads(exc.read(8192))
                code=payload.get('code')
                message=payload.get('message')
            except (ValueError,AttributeError):
                code=message=None
            if code=='42501':
                raise HTTPException(403,'Requested workspace is unavailable or access is denied') from None
            if code=='22023':
                raise HTTPException(422,'Invalid input') from None
            if code=='P0001':
                # Only trust an exact, known quota signal from its expected RPC.
                if path=='/rest/v1/rpc/jc_reserve_document' and message=='Document quota reached':
                    raise HTTPException(409,'Document quota reached') from None
                if path=='/rest/v1/rpc/jc_create_case' and message=='Case quota reached':
                    raise HTTPException(409,'Case quota reached') from None
                raise HTTPException(409,'Workspace limit reached') from None
        if exc.code in (401,403):
            raise HTTPException(401,'Verified sign-in required') from None
        if exc.code==429:
            raise HTTPException(429,'Too many requests; try again later') from None
        raise HTTPException(503,'Cloud authentication service unavailable') from None
    except (URLError,TimeoutError,ValueError,OSError):
        raise HTTPException(503,'Cloud authentication service unavailable') from None


def verified_identity(request:WebRequest):
    auth=request.headers.get('authorization','')
    if not re.fullmatch(r'Bearer [A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+',auth) or len(auth)>8192:
        raise HTTPException(401,'Sign in required')
    token=auth[7:]
    # Trust only a response from the verified TLS Supabase Auth endpoint, not client JWT claims.
    user=upstream('/auth/v1/user',token)
    try:
        if not isinstance(user,dict) or not user.get('email') or not user.get('email_confirmed_at'):
            raise ValueError('Unverified')
        uid=str(UUID(user['id']))
    except (ValueError,TypeError,KeyError,AttributeError):
        raise HTTPException(401,'Verified sign-in required') from None
    return token,uid,user['email']


class ProfileInput(BaseModel):
    model_config=ConfigDict(extra='forbid',str_strip_whitespace=True)
    name:str=Field(min_length=1,max_length=200)
    age:int|None=Field(default=None,ge=13,le=120,strict=True)
    profession:Literal['student','lawyer','researcher','other']='other'


@router.get('/config')
def public_config():
    key=config()
    if not key:
        return clean_response({'configured':False,'provider':'supabase','registration_ready':False},503)
    # The publishable key is explicitly intended for public clients. Do not return any secrets.
    return clean_response({'configured':True,'provider':'supabase','url':PROJECT_URL,'publishable_key':key,
                           'registration_ready':False})


@router.get('/status')
def status(identity=Depends(verified_identity)):
    token,uid,email=identity
    profile=upstream('/rest/v1/rpc/jc_get_profile',token,{})
    if profile is not None and not isinstance(profile,dict):
        raise HTTPException(503,'Profile service unavailable')
    return clean_response({'user':{'id':uid,'email':email,'profile':profile},'workspace_ready':False})


@router.put('/profile')
def save_profile(payload:ProfileInput,identity=Depends(verified_identity)):
    token,uid,email=identity
    result=upstream('/rest/v1/rpc/jc_save_profile',token,{'p_name':payload.name,'p_age':payload.age,'p_profession':payload.profession})
    if not isinstance(result,dict):
        raise HTTPException(503,'Profile service unavailable')
    return clean_response({'user':{'id':uid,'email':email,'profile':result},'workspace_ready':False})
