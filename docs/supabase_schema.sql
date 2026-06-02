create table if not exists public.vigil_records (
  table_name text not null,
  sync_id text not null,
  payload jsonb not null,
  updated_at timestamptz not null default now(),
  primary key (table_name, sync_id)
);

create index if not exists vigil_records_table_updated_idx
  on public.vigil_records (table_name, updated_at desc);

create index if not exists vigil_records_payload_gin_idx
  on public.vigil_records using gin (payload);
