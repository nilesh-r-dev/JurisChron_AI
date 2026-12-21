-- Only the caller's verified identity may access its own profile. No direct table grants.
CREATE FUNCTION public.jc_get_profile()
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    uid uuid := auth.uid();
    result jsonb;
BEGIN
    IF uid IS NULL OR NOT EXISTS (SELECT 1 FROM auth.users u WHERE u.id=uid AND u.email_confirmed_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Verified sign-in required' USING ERRCODE='42501';
    END IF;
    SELECT pg_catalog.jsonb_build_object('name',p.name,'age',p.age,'profession',p.profession,
        'role', CASE WHEN EXISTS (SELECT 1 FROM jc_cloud.workspace_admins a WHERE a.user_id=uid) THEN 'owner' ELSE 'member' END)
    INTO result FROM jc_cloud.profiles p WHERE p.user_id=uid;
    RETURN result;
END;
$$;
REVOKE ALL ON FUNCTION public.jc_get_profile() FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.jc_get_profile() TO authenticated;

CREATE FUNCTION public.jc_save_profile(p_name text, p_age integer, p_profession text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    uid uuid := auth.uid();
    clean_name text := pg_catalog.btrim(p_name);
BEGIN
    IF uid IS NULL OR NOT EXISTS (SELECT 1 FROM auth.users u WHERE u.id=uid AND u.email_confirmed_at IS NOT NULL) THEN
        RAISE EXCEPTION 'Verified sign-in required' USING ERRCODE='42501';
    END IF;
    IF clean_name IS NULL OR pg_catalog.char_length(clean_name) NOT BETWEEN 1 AND 200
        OR (p_age IS NOT NULL AND p_age NOT BETWEEN 13 AND 120)
        OR p_profession IS NULL OR p_profession NOT IN ('student','lawyer','researcher','other') THEN
        RAISE EXCEPTION 'Invalid profile' USING ERRCODE='22023';
    END IF;
    INSERT INTO jc_cloud.profiles(user_id,name,age,profession)
        VALUES (uid,clean_name,p_age,p_profession)
    ON CONFLICT (user_id) DO UPDATE SET name=EXCLUDED.name,age=EXCLUDED.age,profession=EXCLUDED.profession;
    RETURN public.jc_get_profile();
END;
$$;
REVOKE ALL ON FUNCTION public.jc_save_profile(text,integer,text) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.jc_save_profile(text,integer,text) TO authenticated;

-- Private storage bucket will be created through Storage API/dashboard in the next step.
-- This restrictive guard protects the reserved bucket even if other permissive policies exist.
-- Do not grant any uploads before the document lifecycle and storage quota checks are ready.
CREATE POLICY jc_private_documents_closed ON storage.objects AS RESTRICTIVE
    FOR ALL TO PUBLIC USING (bucket_id <> 'jc-private-documents')
    WITH CHECK (bucket_id <> 'jc-private-documents');
