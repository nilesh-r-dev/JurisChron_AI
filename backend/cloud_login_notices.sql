-- JurisChron login-notice deduplication. No credentials, recipients, or case data.
CREATE TABLE IF NOT EXISTS jc_cloud.login_notices (
    session_id uuid PRIMARY KEY,
    user_id uuid NOT NULL REFERENCES auth.users(id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    status text NOT NULL DEFAULT 'reserved' CHECK(status IN ('reserved','sent','failed'))
);
ALTER TABLE jc_cloud.login_notices ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.login_notices FORCE ROW LEVEL SECURITY;
REVOKE ALL ON TABLE jc_cloud.login_notices FROM PUBLIC, anon, authenticated, service_role;
CREATE INDEX IF NOT EXISTS login_notices_user_time_idx ON jc_cloud.login_notices(user_id,created_at DESC);
CREATE INDEX IF NOT EXISTS login_notices_time_idx ON jc_cloud.login_notices(created_at DESC);
