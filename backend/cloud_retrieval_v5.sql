-- Additive migration: original files and protected tables are unchanged.
ALTER TABLE jc_cloud.documents
 ADD COLUMN index_status text NOT NULL DEFAULT 'pending' CHECK(index_status IN ('pending','ready','partial','no_text','failed')),
 ADD COLUMN indexed_at timestamptz;

-- Privileged extraction writes are available ONLY to the trusted server's database
-- connection. A client cannot submit fabricated passages through PostgREST.
CREATE FUNCTION jc_auth_internal.jc_store_extracted(p_uid uuid,p_sid uuid,p_id uuid,p_sha text,p_status text,p_chunks jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE d jc_cloud.documents; n integer; total bigint;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM auth.users u JOIN auth.sessions s ON s.user_id=u.id
    JOIN jc_cloud.profiles p ON p.user_id=u.id
    WHERE u.id=p_uid AND s.id=p_sid AND u.email_confirmed_at IS NOT NULL
      AND (s.not_after IS NULL OR s.not_after>pg_catalog.now())) THEN
    RAISE EXCEPTION 'Verified active session required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO d FROM jc_cloud.documents WHERE owner_id=p_uid AND id=p_id AND sha256=p_sha FOR UPDATE;
 IF d.id IS NULL OR NOT EXISTS(SELECT 1 FROM storage.objects o WHERE o.bucket_id='jc-private-documents' AND o.name=d.storage_path) THEN
    RAISE EXCEPTION 'Document unavailable' USING ERRCODE='42501';
 END IF;
 IF d.index_status IN ('ready','partial') THEN
    RETURN jsonb_build_object('index_status',d.index_status,'chunk_count',(SELECT count(*) FROM jc_cloud.document_chunks WHERE owner_id=p_uid AND document_id=p_id));
 END IF;
 IF p_status IS NULL OR p_status NOT IN ('ready','partial','no_text','failed') OR jsonb_typeof(p_chunks) IS DISTINCT FROM 'array' THEN
    RAISE EXCEPTION 'Invalid index result' USING ERRCODE='22023';
 END IF;
 n:=jsonb_array_length(p_chunks);
 IF n>160 OR (n=0)=(p_status IN ('ready','partial')) OR EXISTS (
   SELECT 1 FROM jsonb_array_elements(p_chunks) c WHERE jsonb_typeof(c) IS DISTINCT FROM 'object'
     OR jsonb_typeof(c->'content') IS DISTINCT FROM 'string'
     OR char_length(c->>'content') NOT BETWEEN 1 AND 1600
     OR (c->>'page_no' IS NOT NULL AND ((c->>'page_no') !~ '^[0-9]{1,3}$' OR (c->>'page_no')::integer NOT BETWEEN 1 AND 120))
 ) THEN RAISE EXCEPTION 'Invalid chunk data' USING ERRCODE='22023'; END IF;
 SELECT coalesce(sum(char_length(c->>'content')),0) INTO total FROM jsonb_array_elements(p_chunks) c;
 IF total>220000 THEN RAISE EXCEPTION 'Index size cap reached' USING ERRCODE='22023'; END IF;
 DELETE FROM jc_cloud.document_chunks WHERE owner_id=p_uid AND document_id=p_id;
 INSERT INTO jc_cloud.document_chunks(owner_id,document_id,chunk_no,page_no,content)
 SELECT p_uid,p_id,(ord-1)::integer,(c->>'page_no')::integer,c->>'content'
 FROM jsonb_array_elements(p_chunks) WITH ORDINALITY AS v(c,ord);
 UPDATE jc_cloud.documents SET index_status=p_status,indexed_at=pg_catalog.now() WHERE owner_id=p_uid AND id=p_id;
 RETURN jsonb_build_object('index_status',p_status,'chunk_count',n);
END $$;
REVOKE ALL ON FUNCTION jc_auth_internal.jc_store_extracted(uuid,uuid,uuid,text,text,jsonb) FROM PUBLIC,anon,authenticated,service_role;

CREATE OR REPLACE FUNCTION jc_auth_internal.jc_list_documents(p_case_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); data jsonb;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM jc_cloud.cases c WHERE c.owner_id=uid AND c.id=p_case_id) THEN
    RAISE EXCEPTION 'Case not found' USING ERRCODE='42501';
 END IF;
 SELECT coalesce(jsonb_agg(to_jsonb(d) ORDER BY d.created_at DESC),'[]'::jsonb) INTO data
 FROM (SELECT d.id,d.case_id,d.filename,d.size_bytes,d.media_type,d.sha256,d.created_at,d.index_status,d.indexed_at,
  EXISTS(SELECT 1 FROM storage.objects o WHERE o.bucket_id='jc-private-documents' AND o.name=d.storage_path) AS uploaded,
  (SELECT count(*) FROM jc_cloud.document_chunks c WHERE c.owner_id=uid AND c.document_id=d.id) AS chunk_count
  FROM jc_cloud.documents d WHERE d.owner_id=uid AND d.case_id=p_case_id) d;
 RETURN data;
END $$;

CREATE FUNCTION jc_auth_internal.jc_search_case(p_case_id uuid,p_question text,p_overview boolean)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); q tsquery; terms text[]; result jsonb; indexed_n integer; total_n integer; partial_n integer;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM jc_cloud.cases c WHERE c.owner_id=uid AND c.id=p_case_id) THEN
    RAISE EXCEPTION 'Case not found' USING ERRCODE='42501';
 END IF;
 IF p_overview IS NULL OR p_question IS NULL OR char_length(p_question)>500 OR (NOT p_overview AND char_length(btrim(p_question))=0) THEN
    RAISE EXCEPTION 'Invalid search' USING ERRCODE='22023';
 END IF;
 SELECT count(*),count(*) FILTER(WHERE index_status IN ('ready','partial')),count(*) FILTER(WHERE index_status='partial')
 INTO total_n,indexed_n,partial_n FROM jc_cloud.documents WHERE owner_id=uid AND case_id=p_case_id;
 IF p_overview THEN
    SELECT coalesce(jsonb_agg(to_jsonb(x) ORDER BY x.chunk_no,x.filename,x.document_id),'[]'::jsonb) INTO result
    FROM (SELECT d.id AS document_id,d.filename,c.chunk_no,c.page_no,c.content
          FROM jc_cloud.documents d JOIN jc_cloud.document_chunks c ON c.owner_id=d.owner_id AND c.document_id=d.id
          WHERE d.owner_id=uid AND d.case_id=p_case_id AND d.index_status IN ('ready','partial')
          ORDER BY c.chunk_no,d.filename,d.id LIMIT 8) x;
 ELSE
    SELECT coalesce(array_agg(t),'{}'::text[]) INTO terms FROM (
       SELECT t FROM unnest(tsvector_to_array(to_tsvector('pg_catalog.simple'::regconfig,p_question))) t
       WHERE char_length(t) BETWEEN 1 AND 80 AND NOT t=ANY(ARRAY['a','an','the','is','are','was','were','be','been','of','and','or','to','for','from','on','in','at','as','by','about','me','my','this','that','these','those','it','its','you','your','what','who','which','when','where','why','how','tell','explain','please','give','case','document','documents','above','below','can','could','does','do','did','will','would','should','have','has','had','i','we','they'])
       ORDER BY t LIMIT 24
    ) v;
    IF cardinality(terms)=0 THEN result:='[]'::jsonb;
    ELSE
       SELECT string_agg(quote_literal(t),' | ')::tsquery INTO q FROM unnest(terms) t;
       SELECT coalesce(jsonb_agg(to_jsonb(x)-'rank' ORDER BY x.rank DESC,x.filename,x.chunk_no,x.document_id),'[]'::jsonb) INTO result
       FROM (SELECT d.id AS document_id,d.filename,c.chunk_no,c.page_no,c.content,
             ts_rank_cd(c.search_vector,q,32) AS rank
             FROM jc_cloud.document_chunks c JOIN jc_cloud.documents d ON d.owner_id=c.owner_id AND d.id=c.document_id
             WHERE c.owner_id=uid AND d.case_id=p_case_id AND d.index_status IN ('ready','partial') AND c.search_vector @@ q
             ORDER BY rank DESC,d.filename,c.chunk_no,d.id LIMIT 8) x;
    END IF;
 END IF;
 RETURN jsonb_build_object('sources',result,'documents_total',total_n,'documents_indexed',indexed_n,'documents_partial',partial_n);
END $$;
CREATE FUNCTION public.jc_search_case(p_case_id uuid,p_question text,p_overview boolean)
RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$ SELECT jc_auth_internal.jc_search_case(p_case_id,p_question,p_overview) $$;
REVOKE ALL ON FUNCTION public.jc_search_case(uuid,text,boolean) FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION jc_auth_internal.jc_search_case(uuid,text,boolean) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION public.jc_search_case(uuid,text,boolean) TO authenticated;
GRANT EXECUTE ON FUNCTION jc_auth_internal.jc_search_case(uuid,text,boolean) TO authenticated;
NOTIFY pgrst,'reload schema';
