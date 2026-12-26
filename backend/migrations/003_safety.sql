-- A decision replaced by a newer one before it was sent.
alter table core_outbox drop constraint if exists core_outbox_status_check;
alter table core_outbox add constraint core_outbox_status_check
    check (status in ('pending', 'sent', 'confirmed', 'mismatch', 'failed', 'superseded'));

-- Recent wrong passwords, used to slow down guessing.
create table if not exists login_failures (
    who text not null,
    failed_at timestamptz not null default now()
);
create index if not exists login_failures_who on login_failures (who, failed_at);
alter table login_failures enable row level security;
