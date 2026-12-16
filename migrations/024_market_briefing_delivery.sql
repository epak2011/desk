-- Preserve a frozen multipart message across retries and bound morning delivery.
ALTER TABLE public.notification_outbox ADD COLUMN IF NOT EXISTS text_body TEXT;
ALTER TABLE public.notification_outbox ADD COLUMN IF NOT EXISTS expires_at TIMESTAMPTZ;
