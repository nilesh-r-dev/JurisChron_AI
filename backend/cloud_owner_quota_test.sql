INSERT INTO auth.users(id,email,email_confirmed_at) VALUES
 ('f6000000-0000-4000-8000-000000000001','jc-owner-import-fixture-a@example.invalid',now()),
 ('f6000000-0000-4000-8000-000000000002','jc-owner-import-fixture-b@example.invalid',now());
INSERT INTO auth.sessions(id,user_id) VALUES
 ('f6000000-0000-4000-8000-000000000011','f6000000-0000-4000-8000-000000000001'),
 ('f6000000-0000-4000-8000-000000000012','f6000000-0000-4000-8000-000000000002');
INSERT INTO jc_cloud.profiles(user_id,name,profession) VALUES
 ('f6000000-0000-4000-8000-000000000001','Owner Fixture','student'),
 ('f6000000-0000-4000-8000-000000000002','Member Fixture','student');
INSERT INTO jc_cloud.workspace_admins(user_id) VALUES('f6000000-0000-4000-8000-000000000001');
INSERT INTO jc_cloud.cases(owner_id,id,title) VALUES
 ('f6000000-0000-4000-8000-000000000001','f6000000-0000-4000-8000-000000000021','Fixture owner case'),
 ('f6000000-0000-4000-8000-000000000002','f6000000-0000-4000-8000-000000000022','Fixture member case');
INSERT INTO jc_cloud.documents(owner_id,id,case_id,filename,size_bytes,media_type,storage_path,sha256)
 SELECT owner_id,id,case_id,'fixture-'||n||'.txt',1,'text/plain',owner_id::text||'/'||id::text,repeat('a',64)
 FROM (SELECT c.owner_id,c.id AS case_id,gen_random_uuid() AS id,n FROM jc_cloud.cases c CROSS JOIN generate_series(1,10) n WHERE owner_id IN ('f6000000-0000-4000-8000-000000000001','f6000000-0000-4000-8000-000000000002')) x;
SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claims','{"sub":"f6000000-0000-4000-8000-000000000001","session_id":"f6000000-0000-4000-8000-000000000011","role":"authenticated"}',true);
DO $$
BEGIN
 IF public.jc_reserve_document('f6000000-0000-4000-8000-000000000021','extra.txt',1,'text/plain',repeat('b',64))->>'id' IS NULL THEN RAISE EXCEPTION 'Owner quota check failed'; END IF;
 BEGIN
  PERFORM public.jc_reserve_document('f6000000-0000-4000-8000-000000000022','wrong.txt',1,'text/plain',repeat('c',64));
  RAISE EXCEPTION 'Owner crossed account';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
SELECT set_config('request.jwt.claims','{"sub":"f6000000-0000-4000-8000-000000000002","session_id":"f6000000-0000-4000-8000-000000000012","role":"authenticated"}',true);
DO $$
BEGIN
 BEGIN
  PERFORM public.jc_reserve_document('f6000000-0000-4000-8000-000000000022','extra.txt',1,'text/plain',repeat('b',64));
  RAISE EXCEPTION 'Member quota was widened' USING ERRCODE='22023';
 EXCEPTION WHEN raise_exception THEN NULL; END;
 IF has_schema_privilege('authenticated','jc_cloud','USAGE') THEN RAISE EXCEPTION 'Protected schema exposed'; END IF;
END $$;
RESET ROLE;
