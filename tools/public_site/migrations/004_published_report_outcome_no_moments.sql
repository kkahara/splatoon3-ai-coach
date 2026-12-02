-- Allow soft-empty coaching outcome ``no_moments`` on published reports.
-- Historical rows may still carry ``no_deaths`` for either empty case; new
-- writes distinguish zero death episodes from unselected coaching units.

ALTER TABLE published_reports DROP CONSTRAINT IF EXISTS published_reports_outcome_check;

ALTER TABLE published_reports ADD CONSTRAINT published_reports_outcome_check
    CHECK (
        outcome IS NULL
        OR outcome IN ('coached', 'no_deaths', 'no_moments')
    );
