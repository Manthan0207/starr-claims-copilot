-- Used to limit the total size of one claim.
alter table documents add column if not exists size_bytes int not null default 0;
