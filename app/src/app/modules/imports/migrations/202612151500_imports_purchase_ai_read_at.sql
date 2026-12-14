-- #728: when the AI bill reader was asked about this file, whatever it answered. Every call is paid for, so the
-- business's monthly cap (refdata imports.purchase.ai_reads_per_month) counts these, not only the drafts the reader
-- filled. Null when the reader was not asked. Forward-only and additive: no existing row changes.
alter table imports.purchase_files add column ai_read_at timestamptz;

grant update (ai_read_at) on imports.purchase_files to app_rw;

create index purchase_files_ai_read_at on imports.purchase_files (business_id, ai_read_at) where ai_read_at is not null;
