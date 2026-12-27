-- #851: why the AI bill reader did not fill in a purchase file, as a fixed code (switched off, not configured, a cap
-- reached, no Bedrock model access, unavailable, an unusable reply). Shown on the check screen so the business knows
-- why it has to type the bill in, and so a failing reader can be diagnosed without any value reaching a log. Null when
-- the reader filled the draft or was never needed. Forward-only and additive: no existing row changes.
alter table imports.purchase_files add column ai_outcome text
    constraint purchase_files_ai_outcome_code check (ai_outcome ~ '^[a-z_]{1,40}$');

grant update (ai_outcome) on imports.purchase_files to app_rw;
