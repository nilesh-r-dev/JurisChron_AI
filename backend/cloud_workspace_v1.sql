-- JurisChron cloud schema v1. Private namespace, no user-facing grants.
CREATE TABLE jc_cloud.profiles (
    user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 200),
    age smallint CHECK (age BETWEEN 13 AND 120),
    profession text NOT NULL DEFAULT 'other'
        CHECK (profession IN ('student','lawyer','researcher','other')),
    created_at timestamptz NOT NULL DEFAULT now()
);

-- Only trusted administrative provisioning may insert into this table.
CREATE TABLE jc_cloud.workspace_admins (
    user_id uuid PRIMARY KEY REFERENCES auth.users(id) ON DELETE CASCADE,
    granted_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE jc_cloud.cases (
    owner_id uuid NOT NULL REFERENCES jc_cloud.profiles(user_id) ON DELETE CASCADE,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id,id)
);

CREATE TABLE jc_cloud.documents (
    owner_id uuid NOT NULL,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    case_id uuid NOT NULL,
    filename text NOT NULL CHECK (char_length(filename) BETWEEN 1 AND 255),
    size_bytes integer NOT NULL CHECK (size_bytes BETWEEN 1 AND 10485760),
    media_type text NOT NULL,
    storage_path text NOT NULL CHECK (char_length(storage_path) BETWEEN 1 AND 512),
    sha256 text CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id,id),
    UNIQUE (owner_id,storage_path),
    FOREIGN KEY (owner_id,case_id) REFERENCES jc_cloud.cases(owner_id,id) ON DELETE CASCADE
);
CREATE INDEX documents_case_idx ON jc_cloud.documents(owner_id,case_id);

CREATE TABLE jc_cloud.document_chunks (
    owner_id uuid NOT NULL,
    document_id uuid NOT NULL,
    chunk_no integer NOT NULL CHECK (chunk_no >= 0),
    page_no integer CHECK (page_no >= 1),
    content text NOT NULL CHECK (char_length(content) BETWEEN 1 AND 32000),
    search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, content)) STORED,
    PRIMARY KEY (owner_id,document_id,chunk_no),
    FOREIGN KEY (owner_id,document_id) REFERENCES jc_cloud.documents(owner_id,id) ON DELETE CASCADE
);
CREATE INDEX private_chunks_search_idx ON jc_cloud.document_chunks USING gin(search_vector);

CREATE TABLE jc_cloud.sessions (
    owner_id uuid NOT NULL REFERENCES jc_cloud.profiles(user_id) ON DELETE CASCADE,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    case_id uuid,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 200),
    created_at timestamptz NOT NULL DEFAULT now(),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id,id),
    FOREIGN KEY (owner_id,case_id) REFERENCES jc_cloud.cases(owner_id,id) ON DELETE CASCADE
);
CREATE INDEX sessions_recency_idx ON jc_cloud.sessions(owner_id,updated_at DESC);
CREATE INDEX sessions_case_idx ON jc_cloud.sessions(owner_id,case_id);

CREATE TABLE jc_cloud.turns (
    owner_id uuid NOT NULL,
    id uuid NOT NULL DEFAULT gen_random_uuid(),
    session_id uuid NOT NULL,
    seq integer NOT NULL CHECK (seq >= 1),
    question text NOT NULL CHECK (char_length(question) BETWEEN 1 AND 32000),
    answer text NOT NULL DEFAULT '',
    status text NOT NULL DEFAULT 'pending',
    sources jsonb NOT NULL DEFAULT '[]'::jsonb CHECK (jsonb_typeof(sources)='array'),
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id,id),
    UNIQUE (owner_id,session_id,seq),
    FOREIGN KEY (owner_id,session_id) REFERENCES jc_cloud.sessions(owner_id,id) ON DELETE CASCADE
);

CREATE TABLE jc_cloud.feedback (
    owner_id uuid NOT NULL,
    turn_id uuid NOT NULL,
    rating text NOT NULL CHECK (rating IN ('up','down')),
    reason text NOT NULL DEFAULT '',
    comment text NOT NULL DEFAULT '' CHECK (char_length(comment) <= 10000),
    updated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner_id,turn_id),
    FOREIGN KEY (owner_id,turn_id) REFERENCES jc_cloud.turns(owner_id,id) ON DELETE CASCADE
);

-- Shared knowledge is intentionally separate from all private case records.
-- No owner or member permissions are opened until application authentication is ready.
CREATE TABLE jc_cloud.knowledge_sources (
    id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    created_by uuid REFERENCES auth.users(id) ON DELETE SET NULL,
    title text NOT NULL CHECK (char_length(title) BETWEEN 1 AND 500),
    source_url text,
    authority text,
    jurisdiction text NOT NULL DEFAULT 'India',
    edition_date date,
    source_type text NOT NULL CHECK (source_type IN ('law','judgment','lesson','public_reference')),
    status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft','published','archived')),
    published_at timestamptz,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (status <> 'published' OR published_at IS NOT NULL)
);

CREATE TABLE jc_cloud.knowledge_chunks (
    source_id uuid NOT NULL REFERENCES jc_cloud.knowledge_sources(id) ON DELETE CASCADE,
    chunk_no integer NOT NULL CHECK (chunk_no >= 0),
    locator text,
    content text NOT NULL CHECK (char_length(content) BETWEEN 1 AND 32000),
    search_vector tsvector GENERATED ALWAYS AS (to_tsvector('simple'::regconfig, content)) STORED,
    PRIMARY KEY (source_id,chunk_no)
);
CREATE INDEX shared_chunks_search_idx ON jc_cloud.knowledge_chunks USING gin(search_vector);

-- With no policies, RLS is default-deny. No Data API permissions are granted.
ALTER TABLE jc_cloud.profiles ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.profiles FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.workspace_admins ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.workspace_admins FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.cases ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.cases FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.documents ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.documents FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.document_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.document_chunks FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.sessions ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.sessions FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.turns ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.turns FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.feedback ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.feedback FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.knowledge_sources ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.knowledge_sources FORCE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.knowledge_chunks ENABLE ROW LEVEL SECURITY;
ALTER TABLE jc_cloud.knowledge_chunks FORCE ROW LEVEL SECURITY;

REVOKE ALL ON ALL TABLES IN SCHEMA jc_cloud FROM PUBLIC, anon, authenticated, service_role;
ALTER DEFAULT PRIVILEGES IN SCHEMA jc_cloud REVOKE ALL ON TABLES FROM PUBLIC, anon, authenticated, service_role;
