BEGIN;
INSERT INTO auth.users(id,email,email_confirmed_at) VALUES ('f3000000-0000-4000-8000-000000000001','jc-ui-test-a@example.invalid',now()),('f3000000-0000-4000-8000-000000000002','jc-ui-test-b@example.invalid',now());
INSERT INTO jc_cloud.profiles(user_id,name,profession) VALUES ('f3000000-0000-4000-8000-000000000001','Fixture A','student'),('f3000000-0000-4000-8000-000000000002','Fixture B','student');
INSERT INTO jc_cloud.cases(owner_id,id,title) VALUES('f3000000-0000-4000-8000-000000000001','f3000000-0000-4000-8000-000000000011','Fixture A case'),('f3000000-0000-4000-8000-000000000002','f3000000-0000-4000-8000-000000000012','Fixture B case');
INSERT INTO jc_cloud.documents(owner_id,id,case_id,filename,size_bytes,media_type,storage_path,index_status) VALUES('f3000000-0000-4000-8000-000000000001','f3000000-0000-4000-8000-000000000021','f3000000-0000-4000-8000-000000000011','fixture.txt',100,'text/plain','f3000000-0000-4000-8000-000000000001/f3000000-0000-4000-8000-000000000021','ready');
INSERT INTO jc_cloud.document_chunks(owner_id,document_id,chunk_no,content) VALUES('f3000000-0000-4000-8000-000000000001','f3000000-0000-4000-8000-000000000021',0,'Synthetic passage on 10 January 2024.');
INSERT INTO jc_cloud.sessions(owner_id,id,title) VALUES('f3000000-0000-4000-8000-000000000001','f3000000-0000-4000-8000-000000000031','Fixture A conversation');
DO $$ DECLARE a uuid:='f3000000-0000-4000-8000-000000000001'; b uuid:='f3000000-0000-4000-8000-000000000002'; cid uuid:='f3000000-0000-4000-8000-000000000011'; sid uuid:='f3000000-0000-4000-8000-000000000031'; r record; n int; BEGIN
SELECT c.id,c.title,c.created_at,count(d.id)::int AS document_count, coalesce(sum((SELECT count(*) FROM jc_cloud.document_chunks p WHERE p.owner_id=d.owner_id AND p.document_id=d.id)),0)::int AS record_count INTO r FROM jc_cloud.cases c LEFT JOIN jc_cloud.documents d ON d.owner_id=c.owner_id AND d.case_id=c.id WHERE c.owner_id=a GROUP BY c.id,c.title,c.created_at ORDER BY c.created_at DESC;
IF r.id IS DISTINCT FROM cid OR r.document_count<>1 OR r.record_count<>1 THEN RAISE EXCEPTION 'overview mismatch';END IF;
SELECT count(*) INTO n FROM jc_cloud.documents d JOIN jc_cloud.document_chunks p ON p.owner_id=d.owner_id AND p.document_id=d.id WHERE d.owner_id=b AND d.case_id=cid AND d.index_status IN ('ready','partial');IF n<>0 THEN RAISE EXCEPTION 'wrong-account data leak';END IF;
SELECT count(*) INTO n FROM jc_cloud.documents d JOIN jc_cloud.document_chunks p ON p.owner_id=d.owner_id AND p.document_id=d.id WHERE d.owner_id=a AND d.case_id=cid AND d.index_status IN ('ready','partial');IF n<>1 THEN RAISE EXCEPTION 'missing record';END IF;
UPDATE jc_cloud.sessions SET title='Wrong' WHERE owner_id=b AND id=sid;GET DIAGNOSTICS n=ROW_COUNT;IF n<>0 THEN RAISE EXCEPTION 'wrong-account rename';END IF;
UPDATE jc_cloud.sessions SET title='Renamed' WHERE owner_id=a AND id=sid;GET DIAGNOSTICS n=ROW_COUNT;IF n<>1 THEN RAISE EXCEPTION 'rename failed';END IF;
IF has_schema_privilege('authenticated','jc_cloud','USAGE') OR has_table_privilege('anon','jc_cloud.document_chunks','SELECT') THEN RAISE EXCEPTION 'unexpected public access';END IF;
END $$;
ROLLBACK;
SELECT 'PASS: original interface overview, records, wrong-account denial, rename and private schema' result;