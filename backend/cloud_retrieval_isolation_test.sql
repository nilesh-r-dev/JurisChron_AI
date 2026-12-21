-- Run only after v5 functions exist. All fixture rows are rolled back.
BEGIN;
INSERT INTO auth.users(id,email,email_confirmed_at) VALUES
 ('f1000000-0000-4000-8000-000000000001','jc-index-fixture-a@example.invalid',now()),
 ('f1000000-0000-4000-8000-000000000002','jc-index-fixture-b@example.invalid',now());
INSERT INTO auth.sessions(id,user_id) VALUES
 ('f1000000-0000-4000-8000-000000000011','f1000000-0000-4000-8000-000000000001'),
 ('f1000000-0000-4000-8000-000000000012','f1000000-0000-4000-8000-000000000002');
INSERT INTO jc_cloud.profiles(user_id,name,profession) VALUES
 ('f1000000-0000-4000-8000-000000000001','Fixture A','student'),
 ('f1000000-0000-4000-8000-000000000002','Fixture B','lawyer');
INSERT INTO jc_cloud.cases(owner_id,id,title) VALUES
 ('f1000000-0000-4000-8000-000000000001','f1000000-0000-4000-8000-000000000021','Fixture A'),
 ('f1000000-0000-4000-8000-000000000002','f1000000-0000-4000-8000-000000000022','Fixture B');
INSERT INTO jc_cloud.documents(owner_id,id,case_id,filename,size_bytes,media_type,storage_path,sha256) VALUES
 ('f1000000-0000-4000-8000-000000000001','f1000000-0000-4000-8000-000000000031','f1000000-0000-4000-8000-000000000021','fixture-a.pdf',10,'application/pdf','f1000000-0000-4000-8000-000000000001/f1000000-0000-4000-8000-000000000031',repeat('a',64)),
 ('f1000000-0000-4000-8000-000000000002','f1000000-0000-4000-8000-000000000032','f1000000-0000-4000-8000-000000000022','fixture-b.pdf',10,'application/pdf','f1000000-0000-4000-8000-000000000002/f1000000-0000-4000-8000-000000000032',repeat('b',64));
INSERT INTO storage.objects(bucket_id,name) VALUES
 ('jc-private-documents','f1000000-0000-4000-8000-000000000001/f1000000-0000-4000-8000-000000000031'),
 ('jc-private-documents','f1000000-0000-4000-8000-000000000002/f1000000-0000-4000-8000-000000000032');
DO $$
DECLARE r jsonb;
BEGIN
 r:=jc_auth_internal.jc_store_extracted('f1000000-0000-4000-8000-000000000001','f1000000-0000-4000-8000-000000000011','f1000000-0000-4000-8000-000000000031',repeat('a',64),'ready','[{"content":"Invoice alpha amount 150000", "page_no":2}]');
 IF r->>'chunk_count'<>'1' OR r->>'index_status'<>'ready' THEN RAISE EXCEPTION 'Index write failed';END IF;
 BEGIN
  PERFORM jc_auth_internal.jc_store_extracted('f1000000-0000-4000-8000-000000000002','f1000000-0000-4000-8000-000000000011','f1000000-0000-4000-8000-000000000032',repeat('b',64),'ready','[{"content":"tampered"}]');
  RAISE EXCEPTION 'Cross-session write accepted';
 EXCEPTION WHEN insufficient_privilege THEN NULL; END;
 r:=jc_auth_internal.jc_store_extracted('f1000000-0000-4000-8000-000000000002','f1000000-0000-4000-8000-000000000012','f1000000-0000-4000-8000-000000000032',repeat('b',64),'ready','[{"content":"Invoice beta amount 9000", "page_no":5}]');
 IF r->>'chunk_count'<>'1' THEN RAISE EXCEPTION 'Index write B failed'; END IF;
END $$;
SET LOCAL ROLE authenticated;
SELECT set_config('request.jwt.claims','{"sub":"f1000000-0000-4000-8000-000000000001","session_id":"f1000000-0000-4000-8000-000000000011","role":"authenticated"}',true);
DO $$
DECLARE r jsonb;
BEGIN
 r:=public.jc_search_case('f1000000-0000-4000-8000-000000000021','What is the invoice amount?',false);
 IF jsonb_array_length(r->'sources')<>1 OR r->'sources'->0->>'page_no'<>'2' OR r::text NOT LIKE '%150000%' OR r::text LIKE '%9000%' THEN RAISE EXCEPTION 'Source match or ownership failed'; END IF;
 r:=public.jc_search_case('f1000000-0000-4000-8000-000000000021','unrelatedzebra',false);
 IF jsonb_array_length(r->'sources')<>0 THEN RAISE EXCEPTION 'Unrelated result returned';END IF;
 r:=public.jc_search_case('f1000000-0000-4000-8000-000000000021','',true);
 IF jsonb_array_length(r->'sources')<>1 THEN RAISE EXCEPTION 'Overview failed';END IF;
 BEGIN
  PERFORM public.jc_search_case('f1000000-0000-4000-8000-000000000022','invoice',false);
  RAISE EXCEPTION 'Cross-account search accepted';
 EXCEPTION WHEN insufficient_privilege THEN NULL;END;
 IF has_function_privilege('authenticated','jc_auth_internal.jc_store_extracted(uuid,uuid,uuid,text,text,jsonb)','EXECUTE') THEN RAISE EXCEPTION 'Client can forge chunks';END IF;
END $$;
RESET ROLE;
SET LOCAL ROLE anon;
DO $$
BEGIN
 BEGIN
  PERFORM public.jc_search_case('f1000000-0000-4000-8000-000000000021','invoice',false);
  RAISE EXCEPTION 'Anonymous search accepted';
 EXCEPTION WHEN insufficient_privilege THEN NULL;END;
END $$;
RESET ROLE;

ROLLBACK;
SELECT 'PASS: account-isolated document indexing and search' AS result;
