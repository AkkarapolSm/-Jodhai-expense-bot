-- Create budgets table for monthly category/overall spending limits and 80%/100% alerts
CREATE TABLE IF NOT EXISTS public.budgets (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id UUID NOT NULL REFERENCES public.users(id) ON DELETE CASCADE,
    category TEXT NOT NULL, -- e.g. 'อาหาร', 'เดินทาง', or 'ทั้งหมด' for overall monthly budget
    monthly_limit NUMERIC(12, 2) NOT NULL CHECK (monthly_limit > 0),
    last_alert_month TEXT, -- e.g. '2026-12'
    last_alert_level INTEGER NOT NULL DEFAULT 0, -- 0, 80, or 100
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, category)
);

CREATE INDEX IF NOT EXISTS idx_budgets_user_id ON public.budgets(user_id);
