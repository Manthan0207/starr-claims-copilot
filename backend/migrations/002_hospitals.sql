-- Network status of each hospital, as last set by an officer.
create table if not exists hospitals (
    key text primary key,
    name text not null,
    network boolean not null,
    set_by text not null,
    updated_at timestamptz not null default now()
);
alter table hospitals enable row level security;
