-- Replace the legacy numerical quality score with evidence-based statuses.
-- Existing score-derived statuses are migrated conservatively: only explicit
-- recorded failures become Needs Attention; old "passed" does not establish
-- that every relevant check was completed.
DO $$
DECLARE
  constraint_name text;
BEGIN
  FOR constraint_name IN
    SELECT conname
    FROM pg_constraint
    WHERE conrelid = 'public.leads'::regclass
      AND contype = 'c'
      AND pg_get_constraintdef(oid) ILIKE '%validation_status%'
  LOOP
    EXECUTE format('ALTER TABLE public.leads DROP CONSTRAINT %I', constraint_name);
  END LOOP;
END $$;

ALTER TABLE public.leads
  ADD CONSTRAINT leads_validation_status_check
  CHECK (validation_status IN (
    'verified', 'partially_verified', 'needs_attention', 'not_verified'
  )) NOT VALID;

UPDATE public.leads
SET validation_status = CASE
  WHEN validation_status = 'failed' AND (
    validation_details->'website'->>'status' IN ('http_error', 'blocked_or_invalid', 'unreachable')
    OR EXISTS (
      SELECT 1 FROM jsonb_array_elements(COALESCE(validation_details->'emails', '[]'::jsonb)) email_check
      WHERE email_check->>'status' = 'no_mx_record'
         OR (email_check->>'status' = 'not_checked' AND lower(COALESCE(email_check->>'reason', '')) LIKE '%syntax is invalid%')
    )
    OR EXISTS (
      SELECT 1 FROM jsonb_array_elements(COALESCE(hunter_verification_results, '[]'::jsonb)) hunter_check
      WHERE hunter_check->>'status' IN ('invalid', 'accept_all', 'disposable', 'webmail')
    )
  ) THEN 'needs_attention'
  WHEN validation_status IN ('passed', 'warning') THEN 'partially_verified'
  ELSE 'not_verified'
END;

ALTER TABLE public.leads VALIDATE CONSTRAINT leads_validation_status_check;
ALTER TABLE public.leads
  ALTER COLUMN validation_status SET DEFAULT 'not_verified',
  ALTER COLUMN validation_status SET NOT NULL;

DROP INDEX IF EXISTS public.leads_data_quality_score_idx;
ALTER TABLE public.leads DROP COLUMN IF EXISTS data_quality_score;
