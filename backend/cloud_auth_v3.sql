-- Keep the privileged implementations out of PostgREST's public schema.
CREATE SCHEMA jc_auth_internal;
REVOKE ALL ON SCHEMA jc_auth_internal FROM PUBLIC, anon, authenticated, service_role;
GRANT USAGE ON SCHEMA jc_auth_internal TO authenticated;

ALTER FUNCTION public.jc_get_profile() SET SCHEMA jc_auth_internal;
ALTER FUNCTION public.jc_save_profile(text,integer,text) SET SCHEMA jc_auth_internal;

-- Public RPC wrappers have no elevated rights. The internal implementations
-- only accept the caller's identity from verified JWT claims, never a target ID.
CREATE FUNCTION public.jc_get_profile()
RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path = '' AS $$
    SELECT jc_auth_internal.jc_get_profile();
$$;
REVOKE ALL ON FUNCTION public.jc_get_profile() FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.jc_get_profile() TO authenticated;

CREATE FUNCTION public.jc_save_profile(p_name text,p_age integer,p_profession text)
RETURNS jsonb LANGUAGE sql SECURITY INVOKER SET search_path = '' AS $$
    SELECT jc_auth_internal.jc_save_profile(p_name,p_age,p_profession);
$$;
REVOKE ALL ON FUNCTION public.jc_save_profile(text,integer,text) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION public.jc_save_profile(text,integer,text) TO authenticated;

-- Preserve the original input validation and ownership check. Require a
-- verified user with a current session; direct API callers cannot select a UID.
CREATE OR REPLACE FUNCTION jc_auth_internal.jc_get_profile()
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    uid uuid := auth.uid();
    sid uuid := nullif(auth.jwt()->>'session_id','')::uuid;
    result jsonb;
BEGIN
    IF uid IS NULL OR sid IS NULL OR NOT EXISTS (
        SELECT 1 FROM auth.users u JOIN auth.sessions s ON s.user_id=u.id
        WHERE u.id=uid AND s.id=sid AND u.email_confirmed_at IS NOT NULL
           AND (s.not_after IS NULL OR s.not_after > pg_catalog.now())
    ) THEN
        RAISE EXCEPTION 'Verified active sign-in required' USING ERRCODE='42501';
    END IF;
    SELECT pg_catalog.jsonb_build_object('name',p.name,'age',p.age,'profession',p.profession,
        'role', CASE WHEN EXISTS (SELECT 1 FROM jc_cloud.workspace_admins a WHERE a.user_id=uid) THEN 'owner' ELSE 'member' END)
    INTO result FROM jc_cloud.profiles p WHERE p.user_id=uid;
    RETURN result;
END;
$$;

CREATE OR REPLACE FUNCTION jc_auth_internal.jc_save_profile(p_name text,p_age integer,p_profession text)
RETURNS jsonb LANGUAGE plpgsql SECURITY DEFINER SET search_path = '' AS $$
DECLARE
    uid uuid := auth.uid();
    clean_name text := pg_catalog.btrim(p_name);
BEGIN
    PERFORM jc_auth_internal.jc_get_profile();
    IF clean_name IS NULL OR pg_catalog.char_length(clean_name) NOT BETWEEN 1 AND 200
        OR (p_age IS NOT NULL AND p_age NOT BETWEEN 13 AND 120)
        OR p_profession IS NULL OR p_profession NOT IN ('student','lawyer','researcher','other') THEN
        RAISE EXCEPTION 'Invalid profile' USING ERRCODE='22023';
    END IF;
    INSERT INTO jc_cloud.profiles(user_id,name,age,profession)
        VALUES (uid,clean_name,p_age,p_profession)
    ON CONFLICT (user_id) DO UPDATE SET name=EXCLUDED.name,age=EXCLUDED.age,profession=EXCLUDED.profession;
    RETURN jc_auth_internal.jc_get_profile();
END;
$$;
REVOKE ALL ON FUNCTION jc_auth_internal.jc_get_profile() FROM PUBLIC, anon, authenticated, service_role;
REVOKE ALL ON FUNCTION jc_auth_internal.jc_save_profile(text,integer,text) FROM PUBLIC, anon, authenticated, service_role;
GRANT EXECUTE ON FUNCTION jc_auth_internal.jc_get_profile() TO authenticated;
GRANT EXECUTE ON FUNCTION jc_auth_internal.jc_save_profile(text,integer,text) TO authenticated;
NOTIFY pgrst, 'reload schema';
