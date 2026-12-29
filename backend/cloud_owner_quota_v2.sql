-- Owner quota extension: capacity for 40 cases and 40 documents.
-- Existing account checks, Storage paths, per-file cap, ordinary member quotas,
-- global caps, locking, idempotency, and function grants are unchanged.
CREATE OR REPLACE FUNCTION jc_auth_internal.jc_create_case(p_title text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
DECLARE uid uuid:=jc_auth_internal.jc_require_profile(); item jc_cloud.cases;
BEGIN
    IF p_title IS NULL OR char_length(btrim(p_title)) NOT BETWEEN 1 AND 200 THEN
        RAISE EXCEPTION 'Invalid case title' USING ERRCODE='22023';
    END IF;
    PERFORM pg_advisory_xact_lock(536198242);
    IF (SELECT count(*) FROM jc_cloud.cases WHERE owner_id=uid)>=
        (CASE WHEN EXISTS(SELECT 1 FROM jc_cloud.workspace_admins a WHERE a.user_id=uid) THEN 40 ELSE 25 END)
        OR (SELECT count(*) FROM jc_cloud.cases)>=500 THEN
        RAISE EXCEPTION 'Case quota reached' USING ERRCODE='P0001';
    END IF;
    INSERT INTO jc_cloud.cases(owner_id,title) VALUES(uid,btrim(p_title)) RETURNING * INTO item;
    RETURN jsonb_build_object('id',item.id,'title',item.title,'created_at',item.created_at);
END $function$;

CREATE OR REPLACE FUNCTION jc_auth_internal.jc_reserve_document(p_case_id uuid, p_filename text, p_size_bytes integer, p_media_type text, p_sha256 text)
 RETURNS jsonb
 LANGUAGE plpgsql
 SECURITY DEFINER
 SET search_path TO ''
AS $function$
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
       (CASE WHEN EXISTS(SELECT 1 FROM jc_cloud.workspace_admins a WHERE a.user_id=uid) THEN 40 ELSE 10 END) OR
       (SELECT count(*) FROM jc_cloud.documents)+(SELECT count(*) FROM storage.objects o
          WHERE o.bucket_id='jc-private-documents' AND NOT EXISTS(SELECT 1 FROM jc_cloud.documents d WHERE d.storage_path=o.name))>=50 THEN
        RAISE EXCEPTION 'Document quota reached' USING ERRCODE='P0001';
    END IF;
    INSERT INTO jc_cloud.documents(owner_id,id,case_id,filename,size_bytes,media_type,storage_path,sha256)
    VALUES(uid,doc_id,p_case_id,btrim(p_filename),p_size_bytes,p_media_type,uid::text||'/'||doc_id::text,p_sha256)
    RETURNING * INTO item;
    RETURN jsonb_build_object('id',item.id,'storage_path',item.storage_path);
END $function$;
