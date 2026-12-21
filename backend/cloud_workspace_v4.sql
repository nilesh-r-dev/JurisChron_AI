-- Restricted case/document workspace. No direct grants on jc_cloud.
-- Default per-account and project quotas reserve 10 MiB per document,
-- independent of the client's size claim; no overwrite/delete during pilot.
CREATE FUNCTION jc_auth_internal.jc_require_profile()
RETURNS uuid LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
    IF jc_auth_internal.jc_get_profile() IS NULL THEN
        RAISE EXCEPTION 'Complete your profile first' USING ERRCODE='42501';
    END IF;
    RETURN auth.uid();
END $$;
CREATE FUNCTION jc_auth_internal.jc_list_cases()
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); data jsonb;
BEGIN
    SELECT coalesce(jsonb_agg(to_jsonb(c) ORDER BY c.created_at DESC),'[]'::jsonb) INTO data
      FROM (SELECT id,title,created_at FROM jc_cloud.cases WHERE owner_id=uid LIMIT 50) c;
    RETURN data;
END $$;
CREATE FUNCTION jc_auth_internal.jc_create_case(p_title text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); item jc_cloud.cases;
BEGIN
    IF p_title IS NULL OR char_length(btrim(p_title)) NOT BETWEEN 1 AND 200 THEN
        RAISE EXCEPTION 'Invalid case title' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(536198242);
    IF (SELECT count(*) FROM jc_cloud.cases WHERE owner_id=uid)>=25
        OR (SELECT count(*) FROM jc_cloud.cases)>=500 THEN
        RAISE EXCEPTION 'Case quota reached' USING ERRCODE='P0001';
    END IF;
    INSERT INTO jc_cloud.cases(owner_id,title) VALUES(uid,btrim(p_title)) RETURNING * INTO item;
    RETURN jsonb_build_object('id',item.id,'title',item.title,'created_at',item.created_at);
END $$;
CREATE FUNCTION jc_auth_internal.jc_list_documents(p_case_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); data jsonb;
BEGIN
    IF NOT EXISTS(SELECT 1 FROM jc_cloud.cases c WHERE c.owner_id=uid AND c.id=p_case_id) THEN
        RAISE EXCEPTION 'Case not found' USING ERRCODE='42501';
    END IF;
    SELECT coalesce(jsonb_agg(to_jsonb(d) ORDER BY d.created_at DESC),'[]'::jsonb) INTO data
    FROM (SELECT d.id,d.case_id,d.filename,d.size_bytes,d.media_type,d.sha256,d.created_at,
         EXISTS(SELECT 1 FROM storage.objects o WHERE o.bucket_id='jc-private-documents' AND o.name=d.storage_path) AS uploaded
         FROM jc_cloud.documents d WHERE d.owner_id=uid AND d.case_id=p_case_id) d;
    RETURN data;
END $$;
CREATE FUNCTION jc_auth_internal.jc_reserve_document(p_case_id uuid,p_filename text,p_size_bytes integer,p_media_type text,p_sha256 text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); doc_id uuid:=gen_random_uuid(); item jc_cloud.documents;
BEGIN
    IF NOT EXISTS(SELECT 1 FROM jc_cloud.cases c WHERE c.owner_id=uid AND c.id=p_case_id) THEN
        RAISE EXCEPTION 'Case not found' USING ERRCODE='42501';
    END IF;
    IF p_filename IS NULL OR char_length(btrim(p_filename)) NOT BETWEEN 1 AND 255
       OR p_filename ~ '[[:cntrl:]/\\]' OR p_size_bytes IS NULL OR p_size_bytes NOT BETWEEN 1 AND 10485760
       OR p_media_type IS NULL OR p_media_type NOT IN ('application/pdf','application/vnd.openxmlformats-officedocument.wordprocessingml.document','text/plain')
       OR p_sha256 IS NULL OR p_sha256 !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'Invalid document metadata' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(536198243);
    SELECT * INTO item FROM jc_cloud.documents d WHERE d.owner_id=uid AND d.case_id=p_case_id AND
      d.filename=btrim(p_filename) AND d.sha256=p_sha256 AND d.size_bytes=p_size_bytes AND d.media_type=p_media_type LIMIT 1;
    IF item.id IS NOT NULL THEN
        RETURN jsonb_build_object('id',item.id,'storage_path',item.storage_path);
    END IF;
    IF (SELECT count(*) FROM jc_cloud.documents WHERE owner_id=uid)>=10 OR
       (SELECT count(*) FROM jc_cloud.documents)+(SELECT count(*) FROM storage.objects o
          WHERE o.bucket_id='jc-private-documents' AND NOT EXISTS(SELECT 1 FROM jc_cloud.documents d WHERE d.storage_path=o.name))>=50 THEN
        RAISE EXCEPTION 'Document quota reached' USING ERRCODE='P0001';
    END IF;
    INSERT INTO jc_cloud.documents(owner_id,id,case_id,filename,size_bytes,media_type,storage_path,sha256)
    VALUES(uid,doc_id,p_case_id,btrim(p_filename),p_size_bytes,p_media_type,uid::text||'/'||doc_id::text,p_sha256)
    RETURNING * INTO item;
    RETURN jsonb_build_object('id',item.id,'storage_path',item.storage_path);
END $$;
CREATE FUNCTION jc_auth_internal.jc_get_document(p_document_id uuid)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); item jc_cloud.documents;
BEGIN
    SELECT * INTO item FROM jc_cloud.documents WHERE owner_id=uid AND id=p_document_id;
    IF item.id IS NULL THEN RAISE EXCEPTION 'Document not found' USING ERRCODE='42501'; END IF;
    RETURN jsonb_build_object('id',item.id,'case_id',item.case_id,'filename',item.filename,'size_bytes',item.size_bytes,
      'media_type',item.media_type,'storage_path',item.storage_path,'sha256',item.sha256,
      'uploaded',EXISTS(SELECT 1 FROM storage.objects o WHERE o.bucket_id='jc-private-documents' AND o.name=item.storage_path));
END $$;
CREATE FUNCTION jc_auth_internal.jc_storage_allowed(p_name text)
RETURNS boolean LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE uid uuid;
BEGIN
    BEGIN uid:=jc_auth_internal.jc_require_profile();
    EXCEPTION WHEN insufficient_privilege THEN RETURN false; END;
    RETURN EXISTS(SELECT 1 FROM jc_cloud.documents d WHERE d.owner_id=uid AND d.storage_path=p_name);
END $$;

-- API wrappers are invoker-only. Private code is not exposed by PostgREST.
CREATE FUNCTION public.jc_list_cases() RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$ SELECT jc_auth_internal.jc_list_cases() $$;
CREATE FUNCTION public.jc_create_case(p_title text) RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$ SELECT jc_auth_internal.jc_create_case(p_title) $$;
CREATE FUNCTION public.jc_list_documents(p_case_id uuid) RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$ SELECT jc_auth_internal.jc_list_documents(p_case_id) $$;
CREATE FUNCTION public.jc_reserve_document(p_case_id uuid,p_filename text,p_size_bytes integer,p_media_type text,p_sha256 text) RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$ SELECT jc_auth_internal.jc_reserve_document(p_case_id,p_filename,p_size_bytes,p_media_type,p_sha256) $$;
CREATE FUNCTION public.jc_get_document(p_document_id uuid) RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path='' AS $$ SELECT jc_auth_internal.jc_get_document(p_document_id) $$;

DO $$
DECLARE fn text;
BEGIN
   FOREACH fn IN ARRAY ARRAY['jc_list_cases()','jc_create_case(text)','jc_list_documents(uuid)','jc_reserve_document(uuid,text,integer,text,text)','jc_get_document(uuid)']
   LOOP
      EXECUTE 'REVOKE ALL ON FUNCTION public.'||fn||' FROM PUBLIC,anon,authenticated,service_role';
      EXECUTE 'GRANT EXECUTE ON FUNCTION public.'||fn||' TO authenticated';
      EXECUTE 'REVOKE ALL ON FUNCTION jc_auth_internal.'||fn||' FROM PUBLIC,anon,authenticated,service_role';
      EXECUTE 'GRANT EXECUTE ON FUNCTION jc_auth_internal.'||fn||' TO authenticated';
   END LOOP;
END $$;
REVOKE ALL ON FUNCTION jc_auth_internal.jc_require_profile() FROM PUBLIC,anon,authenticated,service_role;
REVOKE ALL ON FUNCTION jc_auth_internal.jc_storage_allowed(text) FROM PUBLIC,anon,authenticated,service_role;
GRANT EXECUTE ON FUNCTION jc_auth_internal.jc_storage_allowed(text) TO authenticated;

-- Only reserved paths can be read or inserted. Keep anonymous, overwrite,
-- and deletion blocked even if other permissive bucket policies exist.
DROP POLICY jc_private_documents_closed ON storage.objects;
CREATE POLICY jc_private_documents_anon_closed ON storage.objects AS RESTRICTIVE FOR ALL TO anon
  USING(bucket_id<>'jc-private-documents') WITH CHECK(bucket_id<>'jc-private-documents');
CREATE POLICY jc_private_documents_owner_guard ON storage.objects AS RESTRICTIVE FOR ALL TO authenticated
  USING(bucket_id<>'jc-private-documents' OR jc_auth_internal.jc_storage_allowed(name))
  WITH CHECK(bucket_id<>'jc-private-documents' OR jc_auth_internal.jc_storage_allowed(name));
CREATE POLICY jc_private_documents_no_update ON storage.objects AS RESTRICTIVE FOR UPDATE TO authenticated
  USING(bucket_id<>'jc-private-documents') WITH CHECK(bucket_id<>'jc-private-documents');
CREATE POLICY jc_private_documents_no_delete ON storage.objects AS RESTRICTIVE FOR DELETE TO authenticated
  USING(bucket_id<>'jc-private-documents');
CREATE POLICY jc_private_documents_read ON storage.objects FOR SELECT TO authenticated
  USING(bucket_id='jc-private-documents' AND jc_auth_internal.jc_storage_allowed(name));
CREATE POLICY jc_private_documents_insert ON storage.objects FOR INSERT TO authenticated
  WITH CHECK(bucket_id='jc-private-documents' AND jc_auth_internal.jc_storage_allowed(name));
NOTIFY pgrst,'reload schema';
