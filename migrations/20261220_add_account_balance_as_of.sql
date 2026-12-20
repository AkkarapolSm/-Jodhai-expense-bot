ALTER TABLE public.accounts
ADD COLUMN IF NOT EXISTS balance_as_of timestamptz;
