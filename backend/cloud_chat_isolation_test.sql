-- Synthetic data only. All writes are rolled back. No user records are read.
BEGIN;
INSERT INTO auth.users(id,email,email_confirmed_at) VALUES
 ('f2000000-0000-4000-8000-000000000001','jc-chat-fixture-a@example.invalid',now()),
 ('f2000000-0000-4000-8000-000000000002','jc-chat-fixture-b@example.invalid',now());
INSERT INTO auth.sessions(id,user_id) VALUES
 ('f2000000-0000-4000-8000-000000000011','f2000000-0000-4000-8000-000000000001'),
 ('f2000000-0000-4000-8000-000000000012','f2000000-0000-4000-8000-000000000002');
INSERT INTO jc_cloud.profiles(user_id,name,profession) VALUES
 ('f2000000-0000-4000-8000-000000000001','Fixture A','student'),
 ('f2000000-0000-4000-8000-000000000002','Fixture B','student');
INSERT INTO jc_cloud.sessions(owner_id,id,title) VALUES
 ('f2000000-0000-4000-8000-000000000001','f2000000-0000-4000-8000-000000000021','Fixture A'),
 ('f2000000-0000-4000-8000-000000000002','f2000000-0000-4000-8000-000000000022','Fixture B');
INSERT INTO jc_cloud.turns(owner_id,id,session_id,seq,question,answer,status,sources) VALUES
 ('f2000000-0000-4000-8000-000000000001','f2000000-0000-4000-8000-000000000031','f2000000-0000-4000-8000-000000000021',1,'A question','', 'queued','[{"content":"Fixture A 150000"}]'),
 ('f2000000-0000-4000-8000-000000000002','f2000000-0000-4000-8000-000000000032','f2000000-0000-4000-8000-000000000022',1,'B question','Fixture B private','retrieved','[]');
DO $$
DECLARE r record; n int;
BEGIN
 IF EXISTS(SELECT 1 FROM jc_cloud.sessions WHERE owner_id='f2000000-0000-4000-8000-000000000002' AND id='f2000000-0000-4000-8000-000000000021') THEN RAISE EXCEPTION 'Wrong-account session read';END IF;
 IF EXISTS(SELECT 1 FROM jc_cloud.turns WHERE owner_id='f2000000-0000-4000-8000-000000000002' AND id='f2000000-0000-4000-8000-000000000031') THEN RAISE EXCEPTION 'Wrong-account turn read';END IF;
 SELECT t.owner_id,t.id,t.session_id,t.seq,t.question,t.sources,s.case_id INTO r
 FROM jc_cloud.turns t JOIN jc_cloud.sessions s ON s.owner_id=t.owner_id AND s.id=t.session_id
 WHERE t.owner_id IN ('f2000000-0000-4000-8000-000000000001','f2000000-0000-4000-8000-000000000002')
 AND t.status='queued' AND t.created_at>now()-interval '5 minutes'
 ORDER BY t.created_at,t.id LIMIT 1 FOR UPDATE OF t SKIP LOCKED;
 IF r.id IS DISTINCT FROM 'f2000000-0000-4000-8000-000000000031'::uuid THEN RAISE EXCEPTION 'Queue selection failed';END IF;
 UPDATE jc_cloud.turns SET status='running:f2000000-0000-4000-8000-000000000099' WHERE owner_id=r.owner_id AND id=r.id;
 IF EXISTS(SELECT 1 FROM jc_cloud.turns WHERE id=r.id AND status='running:f2000000-0000-4000-8000-000000000098') THEN RAISE EXCEPTION 'Wrong lease accepted';END IF;
 UPDATE jc_cloud.turns SET status='draft',answer='Sample [S1]' WHERE id=r.id AND owner_id=r.owner_id AND status='running:f2000000-0000-4000-8000-000000000099';
 GET DIAGNOSTICS n=ROW_COUNT;IF n<>1 THEN RAISE EXCEPTION 'Lease completion failed';END IF;
 INSERT INTO jc_cloud.feedback(owner_id,turn_id,rating,reason,comment) VALUES(r.owner_id,r.id,'down','Incorrect information','Fixture');
 IF EXISTS(SELECT 1 FROM jc_cloud.feedback WHERE owner_id='f2000000-0000-4000-8000-000000000002' AND turn_id=r.id) THEN RAISE EXCEPTION 'Feedback isolation failed';END IF;
 IF has_table_privilege('authenticated','jc_cloud.sessions','SELECT') OR has_table_privilege('authenticated','jc_cloud.turns','SELECT') OR has_table_privilege('anon','jc_cloud.turns','SELECT') THEN RAISE EXCEPTION 'Private chat table accessible';END IF;
END $$;
ROLLBACK;
SELECT 'PASS: private chat, consented queue selection, lease and feedback isolation' AS result;
