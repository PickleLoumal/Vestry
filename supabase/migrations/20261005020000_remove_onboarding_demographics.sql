UPDATE public.user_onboarding
SET draft = draft - 'age_band' - 'employment_status',
    version = version + 1,
    updated_at = NOW()
WHERE draft ?| ARRAY['age_band', 'employment_status'];

ALTER TABLE public.user_financial_profiles
    DROP COLUMN age_band,
    DROP COLUMN employment_status;
