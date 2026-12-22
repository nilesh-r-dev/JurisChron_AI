-- Additive, private metadata for original Learning Studio entries.
-- Existing source statuses, record content and permissions stay unchanged.
ALTER TABLE jc_cloud.knowledge_sources
 ADD COLUMN IF NOT EXISTS studio_metadata jsonb
 CHECK (studio_metadata IS NULL OR jsonb_typeof(studio_metadata)='object');
