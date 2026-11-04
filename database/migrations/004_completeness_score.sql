-- Rename the public terminology while preserving legacy API/database consumers.
ALTER TABLE public.leads
  ADD COLUMN IF NOT EXISTS completeness_score integer CHECK (completeness_score BETWEEN 0 AND 100),
  ADD COLUMN IF NOT EXISTS completeness_reasons text[] NOT NULL DEFAULT '{}';

DO $$
BEGIN
  IF EXISTS (
    SELECT 1 FROM information_schema.columns
    WHERE table_schema = 'public' AND table_name = 'leads' AND column_name = 'lead_score'
  ) THEN
    UPDATE public.leads
    SET completeness_score = lead_score,
        completeness_reasons = score_reasons
    WHERE completeness_score IS NULL;
  END IF;
END
$$;

UPDATE public.leads
SET completeness_score = 0
WHERE completeness_score IS NULL;

ALTER TABLE public.leads
  ALTER COLUMN completeness_score SET DEFAULT 0,
  ALTER COLUMN completeness_score SET NOT NULL;

CREATE INDEX IF NOT EXISTS leads_completeness_score_idx
  ON public.leads (completeness_score DESC);
