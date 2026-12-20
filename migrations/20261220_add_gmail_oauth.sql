-- Add Google OAuth / Gmail API sync columns to public.users
ALTER TABLE public.users
    ADD COLUMN IF NOT EXISTS gmail_refresh_token TEXT,
    ADD COLUMN IF NOT EXISTS gmail_connected_at TIMESTAMPTZ,
    ADD COLUMN IF NOT EXISTS gmail_last_checked_at TIMESTAMPTZ;

CREATE INDEX IF NOT EXISTS idx_users_gmail_connected
    ON public.users(gmail_connected_at)
    WHERE gmail_refresh_token IS NOT NULL;
