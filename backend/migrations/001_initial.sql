-- Users of the workbench.
create table if not exists users (
    id uuid primary key default gen_random_uuid(),
    email text not null unique,
    name text not null,
    role text not null check (role in ('officer', 'lead')),
    password_hash text not null,
    created_at timestamptz not null default now()
);

create table if not exists claims (
    id uuid primary key default gen_random_uuid(),
    claim_ref text not null unique,
    policy_number text not null,
    source text not null check (source in ('hook', 'upload', 'pack')),
    network boolean,
    network_source text,
    status text not null default 'queued'
        check (status in ('queued', 'processing', 'ready', 'failed', 'decided')),
    error text,
    record jsonb,
    received_at timestamptz not null default now(),
    started_at timestamptz,
    ready_at timestamptz,
    decided_at timestamptz
);
create index if not exists claims_queue on claims (status, received_at);

create table if not exists documents (
    id uuid primary key default gen_random_uuid(),
    claim_id uuid not null references claims on delete cascade,
    position int not null,
    file_name text not null,
    source_url text,
    storage_path text,
    sha256 text,
    status text not null default 'queued' check (status in ('queued', 'ready', 'failed')),
    error text
);
create index if not exists documents_claim on documents (claim_id);

create table if not exists pages (
    id uuid primary key default gen_random_uuid(),
    document_id uuid not null references documents on delete cascade,
    claim_id uuid not null references claims on delete cascade,
    number int not null,
    image_path text,
    doc_type text not null,
    data jsonb not null,
    reader text not null,
    issues jsonb not null default '[]',
    duration_ms int not null default 0,
    unique (document_id, number)
);
create index if not exists pages_claim on pages (claim_id);

-- Page results by file content, so an identical file is never read twice.
create table if not exists page_cache (
    sha256 text not null,
    number int not null,
    reader_version text not null,
    payload jsonb not null,
    created_at timestamptz not null default now(),
    primary key (sha256, number, reader_version)
);

create table if not exists bill_keys (
    claim_id uuid not null references claims on delete cascade,
    page_id uuid not null,
    key text not null,
    primary key (claim_id, page_id, key)
);
create index if not exists bill_keys_key on bill_keys (key);

create table if not exists policies (
    policy_number text primary key,
    data jsonb not null,
    fetched_at timestamptz not null default now()
);

create table if not exists adjudications (
    id uuid primary key default gen_random_uuid(),
    claim_id uuid not null references claims on delete cascade,
    ruleset_version text not null,
    claim_type text not null,
    decision text not null,
    payable_amount int not null,
    total_billed numeric(14, 2) not null,
    result jsonb not null,
    signals jsonb not null default '[]',
    is_current boolean not null default true,
    created_at timestamptz not null default now()
);
create unique index if not exists adjudications_current on adjudications (claim_id) where is_current;

create table if not exists explanations (
    adjudication_id uuid primary key references adjudications on delete cascade,
    source text not null,
    items jsonb not null,
    created_at timestamptz not null default now()
);

create table if not exists decisions (
    id uuid primary key default gen_random_uuid(),
    claim_id uuid not null references claims on delete cascade,
    adjudication_id uuid not null references adjudications on delete cascade,
    officer_id uuid not null references users,
    is_override boolean not null,
    decision text not null,
    payable_amount int not null,
    reason text not null,
    created_at timestamptz not null default now()
);
create index if not exists decisions_claim on decisions (claim_id, created_at);

-- Decisions waiting to reach the core system.
create table if not exists core_outbox (
    decision_id uuid primary key references decisions on delete cascade,
    claim_id uuid not null references claims on delete cascade,
    request_id text not null unique,
    status text not null default 'pending'
        check (status in ('pending', 'sent', 'confirmed', 'mismatch', 'failed')),
    reference_number text,
    core_status text,
    last_error text,
    updated_at timestamptz not null default now()
);

create table if not exists core_sessions (
    token text primary key,
    calls int not null default 0,
    created_at timestamptz not null default now()
);

create table if not exists jobs (
    id bigint generated always as identity primary key,
    kind text not null,
    claim_id uuid references claims on delete cascade,
    payload jsonb not null default '{}',
    status text not null default 'queued' check (status in ('queued', 'running', 'done', 'dead')),
    -- Lower numbers run first.
    priority int not null,
    attempts int not null default 0,
    run_after timestamptz not null default now(),
    locked_until timestamptz,
    last_error text,
    created_at timestamptz not null default now(),
    finished_at timestamptz
);
create index if not exists jobs_open on jobs (priority, id) where status in ('queued', 'running');
create index if not exists jobs_claim on jobs (claim_id, kind, status);

create table if not exists step_timings (
    id bigint generated always as identity primary key,
    claim_id uuid references claims on delete cascade,
    step text not null,
    duration_ms int not null,
    created_at timestamptz not null default now()
);

create table if not exists llm_calls (
    id bigint generated always as identity primary key,
    claim_id uuid references claims on delete cascade,
    purpose text not null,
    model text not null,
    input_tokens int not null default 0,
    output_tokens int not null default 0,
    duration_ms int not null default 0,
    succeeded boolean not null,
    created_at timestamptz not null default now()
);

create table if not exists audit_log (
    id bigint generated always as identity primary key,
    claim_id uuid,
    claim_ref text,
    actor text not null,
    action text not null,
    detail jsonb not null default '{}',
    created_at timestamptz not null default now()
);
create index if not exists audit_log_claim on audit_log (claim_id, id);

-- The audit log can only be added to.
create or replace function reject_audit_change() returns trigger language plpgsql as $$
begin
    raise exception 'audit_log is append-only';
end;
$$;
drop trigger if exists audit_log_append_only on audit_log;
create trigger audit_log_append_only
    before update or delete on audit_log
    for each row execute function reject_audit_change();

-- Row level security with no policies blocks Supabase's public API from every table.
do $$
declare name text;
begin
    for name in select tablename from pg_tables where schemaname = current_schema() loop
        execute format('alter table %I enable row level security', name);
    end loop;
end;
$$;
