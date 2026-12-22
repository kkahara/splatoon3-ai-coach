-- PostgreSQL-only text reports (match-v2) must not pretend to be R2-backed.
-- v1 rows remain storage_provider = 'r2' with a required bucket.

ALTER TABLE published_reports
    ALTER COLUMN bucket DROP NOT NULL;

ALTER TABLE published_reports
    DROP CONSTRAINT IF EXISTS published_reports_storage_provider_check;

ALTER TABLE published_reports
    ADD CONSTRAINT published_reports_storage_provider_check
    CHECK (storage_provider IN ('r2', 'postgres'));

ALTER TABLE published_reports
    DROP CONSTRAINT IF EXISTS published_reports_storage_mode_check;

ALTER TABLE published_reports
    ADD CONSTRAINT published_reports_storage_mode_check
    CHECK (
        (
            storage_provider = 'r2'
            AND bucket IS NOT NULL
        )
        OR (
            storage_provider = 'postgres'
            AND bundle_key IS NULL
            AND bundle_sha256 IS NULL
        )
    );
