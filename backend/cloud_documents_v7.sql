-- Additive migration: existing evidence is untouched. Deletion is staged by
-- the authenticated backend, and object bytes are removed through Storage API.
ALTER TABLE jc_cloud.documents ADD COLUMN deletion_pending boolean NOT NULL DEFAULT false;
ALTER TABLE jc_cloud.documents ADD CONSTRAINT jc_documents_pending_not_indexed
 CHECK (NOT deletion_pending OR index_status='failed');

CREATE FUNCTION jc_auth_internal.jc_storage_deletable(p_name text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid;
BEGIN
    BEGIN uid:=jc_auth_internal.jc_require_profile();
    EXCEPTION WHEN insufficient_privilege THEN RETURN false; END;
    RETURN EXISTS(SELECT 1 FROM jc_cloud.documents d
        WHERE d.owner_id=uid AND d.storage_path=p_name AND d.deletion_pending);
END $$;

CREATE FUNCTION jc_auth_internal.jc_storage_insertable(p_name text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid;
BEGIN
    BEGIN uid:=jc_auth_internal.jc_require_profile();
    EXCEPTION WHEN insufficient_privilege THEN RETURN false; END;
    -- Serialize the final object INSERT with the deletion marker. An upload
    -- that finishes before the marker is visible will be removed by DELETE.
    PERFORM 1 FROM jc_cloud.documents d
        WHERE d.owner_id=uid AND d.storage_path=p_name AND NOT d.deletion_pending
        FOR UPDATE;
    RETURN FOUND;
END $$;
REVOKE ALL ON FUNCTION jc_auth_internal.jc_storage_deletable(text) FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION jc_auth_internal.jc_storage_insertable(text) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION jc_auth_internal.jc_storage_deletable(text) TO authenticated;
GRANT EXECUTE ON FUNCTION jc_auth_internal.jc_storage_insertable(text) TO authenticated;

-- Keep existing restrictive owner/anonymous/no-update guards. This restrictive
-- guard overrides any unrelated permissive DELETE policy for this bucket.
ALTER POLICY jc_private_documents_no_delete ON storage.objects
 USING (bucket_id<>'jc-private-documents' OR jc_auth_internal.jc_storage_deletable(name));
CREATE POLICY jc_private_documents_delete ON storage.objects FOR DELETE TO authenticated
 USING (bucket_id='jc-private-documents' AND jc_auth_internal.jc_storage_deletable(name));
CREATE POLICY jc_private_documents_insert_guard ON storage.objects AS RESTRICTIVE FOR INSERT TO authenticated
 WITH CHECK (bucket_id<>'jc-private-documents' OR jc_auth_internal.jc_storage_insertable(name));

CREATE OR REPLACE FUNCTION jc_auth_internal.jc_get_document(p_document_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); item jc_cloud.documents;
BEGIN
    SELECT * INTO item FROM jc_cloud.documents WHERE owner_id=uid AND id=p_document_id;
    IF item.id IS NULL THEN RAISE EXCEPTION 'Document not found' USING ERRCODE='42501'; END IF;
    RETURN jsonb_build_object('id',item.id,'case_id',item.case_id,'filename',item.filename,'size_bytes',item.size_bytes,
      'media_type',item.media_type,'storage_path',item.storage_path,'sha256',item.sha256,
      'deletion_pending',item.deletion_pending,
      'uploaded',EXISTS(SELECT 1 FROM storage.objects o WHERE o.bucket_id='jc-private-documents' AND o.name=item.storage_path));
END $$;

CREATE OR REPLACE FUNCTION jc_auth_internal.jc_reserve_document(p_case_id uuid,p_filename text,p_size_bytes integer,p_media_type text,p_sha256 text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); doc_id uuid:=gen_random_uuid(); item jc_cloud.documents;
BEGIN
    IF NOT EXISTS(SELECT 1 FROM jc_cloud.cases c WHERE c.owner_id=uid AND c.id=p_case_id) THEN
        RAISE EXCEPTION 'Case not found' USING ERRCODE='42501';
    END IF;
    IF p_filename IS NULL OR char_length(btrim(p_filename)) NOT BETWEEN 1 AND 255
       OR p_filename ~ '[[:cntrl:]/\\]' OR p_size_bytes IS NULL OR p_size_bytes NOT BETWEEN 1 AND 10485760
       OR p_media_type IS NULL OR p_media_type NOT IN ('application/pdf','application/vnd.openxmlformats-officedocument.wordprocessingml.document','text/plain','image/jpeg','image/png','image/webp')
       OR p_sha256 IS NULL OR p_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'Invalid document metadata' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(536198243);
    SELECT * INTO item FROM jc_cloud.documents d WHERE d.owner_id=uid AND d.case_id=p_case_id AND
      NOT d.deletion_pending AND d.filename=btrim(p_filename) AND d.sha256=p_sha256 AND d.size_bytes=p_size_bytes AND d.media_type=p_media_type LIMIT 1;
    IF item.id IS NOT NULL THEN
        RETURN jsonb_build_object('id',item.id,'storage_path',item.storage_path);
    END IF;
    IF (SELECT count(*) FROM jc_cloud.documents WHERE owner_id=uid)>=
       (CASE WHEN EXISTS(SELECT 1 FROM jc_cloud.workspace_admins a WHERE a.user_id=uid) THEN 25 ELSE 10 END) OR
       (SELECT count(*) FROM jc_cloud.documents)+(SELECT count(*) FROM storage.objects o
          WHERE o.bucket_id='jc-private-documents' AND NOT EXISTS(SELECT 1 FROM jc_cloud.documents d WHERE d.storage_path=o.name))>=50 THEN
        RAISE EXCEPTION 'Document quota reached' USING ERRCODE='P0001';
    END IF;
    INSERT INTO jc_cloud.documents(owner_id,id,case_id,filename,size_bytes,media_type,storage_path,sha256)
    VALUES(uid,doc_id,p_case_id,btrim(p_filename),p_size_bytes,p_media_type,uid::text||'/'||doc_id::text,p_sha256)
    RETURNING * INTO item;
    RETURN jsonb_build_object('id',item.id,'storage_path',item.storage_path);
END $$;

CREATE OR REPLACE FUNCTION jc_auth_internal.jc_list_documents(p_case_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); data jsonb;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM jc_cloud.cases c WHERE c.owner_id=uid AND c.id=p_case_id) THEN
    RAISE EXCEPTION 'Case not found' USING ERRCODE='42501';
 END IF;
 SELECT coalesce(jsonb_agg(to_jsonb(d) ORDER BY d.created_at DESC),'[]'::jsonb) INTO data
 FROM (SELECT d.id,d.case_id,d.filename,d.size_bytes,d.media_type,d.sha256,d.created_at,d.index_status,d.indexed_at,d.deletion_pending,
  EXISTS(SELECT 1 FROM storage.objects o WHERE o.bucket_id='jc-private-documents' AND o.name=d.storage_path) AS uploaded,
  (SELECT count(*) FROM jc_cloud.document_chunks c WHERE c.owner_id=uid AND c.document_id=d.id) AS chunk_count
  FROM jc_cloud.documents d WHERE d.owner_id=uid AND d.case_id=p_case_id) d;
 RETURN data;
END $$;

CREATE OR REPLACE FUNCTION jc_auth_internal.jc_store_extracted(p_uid uuid,p_sid uuid,p_id uuid,p_sha text,p_status text,p_chunks jsonb)
RETURNS jsonb LANGUAGE plpgsql SECURITY INVOKER SET search_path='' AS $$
DECLARE d jc_cloud.documents; n integer; total bigint;
BEGIN
 IF NOT EXISTS(SELECT 1 FROM auth.users u JOIN auth.sessions s ON s.user_id=u.id
    JOIN jc_cloud.profiles p ON p.user_id=u.id
    WHERE u.id=p_uid AND s.id=p_sid AND u.email_confirmed_at IS NOT NULL
      AND (s.not_after IS NULL OR s.not_after>pg_catalog.now())) THEN
    RAISE EXCEPTION 'Verified active session required' USING ERRCODE='42501';
 END IF;
 SELECT * INTO d FROM jc_cloud.documents WHERE owner_id=p_uid AND id=p_id AND sha256=p_sha AND NOT deletion_pending FOR UPDATE;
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

NOTIFY pgrst,'reload schema';
