-- Erasing a closed business (issue #699 part 3, D-160) also deletes the marketplaces' own GSTR-1 summaries (#910:
-- imports.marketplace_summaries, before imports.uploads, which it points at). The function is 202612281510's, word for
-- word, with that one step added. Owner, EXECUTE grants and everything else stay as they were.
grant create on schema identity to erasure_owner;
set role erasure_owner;
create or replace function identity.erase_closed_business(b uuid) returns jsonb
language plpgsql volatile security definer set search_path = pg_catalog, pg_temp as $$
declare
    -- schema, table, the column that names the business. Children before parents.
    steps constant text[][] := array[
        ['business', 'filing_frequency_history', 'business_id'],
        ['business', 'logos', 'business_id'],
        ['business', 'marketplace_channels', 'business_id'],
        ['business', 'marketplace_settings', 'business_id'],
        ['business', 'signatures', 'business_id'],
        ['business', 'profiles', 'business_id'],
        ['business', 'series_settings', 'business_id'],
        ['business', 'turnover_bands', 'business_id'],
        ['catalog', 'customers', 'business_id'],
        ['catalog', 'import_rows', 'business_id'],
        ['catalog', 'import_runs', 'business_id'],
        ['catalog', 'product_rate_confirmations', 'business_id'],
        ['catalog', 'product_rate_voids', 'business_id'],
        ['catalog', 'product_rates', 'business_id'],
        ['catalog', 'stock_movements', 'business_id'],
        ['catalog', 'products', 'business_id'],
        ['filing', 'annual_file_events', 'business_id'],
        ['filing', 'annual_return_events', 'business_id'],
        ['filing', 'snapshot_acceptances', 'business_id'],
        ['filing', 'check_acceptances', 'business_id'],
        ['filing', 'due_reminders', 'business_id'],
        ['filing', 'export_files', 'business_id'],
        ['filing', 'instance_events', 'business_id'],
        ['filing', 'period_confirmations', 'business_id'],
        ['filing', 'period_export_files', 'business_id'],
        ['filing', 'period_exports', 'business_id'],
        ['filing', 'snapshot_lines', 'business_id'],
        ['filing', 'snapshot_members', 'business_id'],
        ['filing', 'return_snapshots', 'business_id'],
        ['filing', 'table13_rows', 'business_id'],
        ['filing', 'table13_confirmations', 'business_id'],
        ['filing', 'worksheet_entries', 'business_id'],
        ['filing', 'worksheet_versions', 'business_id'],
        ['filing', 'return_instances', 'business_id'],
        ['identity', 'invitations', 'business_id'],
        ['identity', 'memberships', 'business_id'],
        ['identity', 'retention_credits', 'business_id'],
        ['identity', 'support_grants', 'business_id'],
        ['identity', 'support_request_messages', 'business_id'],
        ['identity', 'support_requests', 'business_id'],
        ['imports', 'bundle_choices', 'business_id'],
        ['imports', 'bundle_uploads', 'business_id'],
        ['imports', 'bundle_files', 'business_id'],
        ['imports', 'bundles', 'business_id'],
        ['imports', 'document_lines', 'business_id'],
        ['imports', 'documents', 'business_id'],
        ['imports', 'gstr2b_records', 'business_id'],
        ['imports', 'gstr2b_files', 'business_id'],
        ['imports', 'own_ai_reviews', 'business_id'],
        ['imports', 'own_ai_drafts', 'business_id'],
        ['imports', 'own_ai_files', 'business_id'],
        ['imports', 'row_resolutions', 'business_id'],
        ['imports', 'import_rows', 'business_id'],
        ['imports', 'marketplace_doc_numbers', 'business_id'],
        ['imports', 'marketplace_summaries', 'business_id'],
        ['imports', 'import_runs', 'business_id'],
        ['imports', 'payout_lines', 'business_id'],
        ['imports', 'payout_files', 'business_id'],
        ['imports', 'period_confirmations', 'business_id'],
        ['imports', 'purchase_review_lines', 'business_id'],
        ['imports', 'purchase_draft_lines', 'business_id'],
        ['imports', 'purchase_notes', 'business_id'],
        ['imports', 'purchase_reviews', 'business_id'],
        ['imports', 'purchase_drafts', 'business_id'],
        ['imports', 'purchase_files', 'business_id'],
        ['platform', 'audit_log', 'business_id'],
        ['platform', 'jobs', 'business_id'],
        ['platform', 'outbox', 'business_id'],
        ['sales', 'document_cancellations', 'business_id'],
        ['sales', 'document_line_taxes', 'business_id'],
        ['sales', 'document_lines', 'business_id'],
        ['sales', 'payment_removals', 'business_id'],
        ['sales', 'payments', 'business_id'],
        ['sales', 'pos_overrides', 'business_id'],
        ['sales', 'documents', 'business_id'],
        ['sales', 'draft_lines', 'business_id'],
        ['sales', 'drafts', 'business_id'],
        ['sales', 'number_series', 'business_id'],
        ['sales', 'payment_settings', 'business_id'],
        ['identity', 'audit_events', 'tenant_id'],
        ['platform', 'idempotency_keys', 'scope']
    ];
    req_id uuid;
    due timestamptz;
    n bigint;
    n_uploads bigint;
    counts jsonb := '{}'::jsonb;
    i int;
begin
    if b is null then
        raise exception using message = 'erase_closed_business needs a business', errcode = '22004';
    end if;
    perform set_config('erasure.business', b::text, true);
    select r.id, r.erase_after into req_id, due from identity.closure_requests r
    where r.business_id = b and r.undone_at is null and r.erased_at is null
    for update;
    if req_id is null or due > now()
       or not exists (select 1 from identity.businesses x where x.id = b and x.status = 'closing') then
        perform set_config('erasure.business', '', true);
        raise exception using message = 'business ' || b::text || ' is not due for erasure', errcode = 'P0002';
    end if;

    for i in 1 .. array_length(steps, 1) loop
        if steps[i][1] = 'imports' and steps[i][2] = 'import_runs' then
            execute 'with u as (delete from imports.uploads where business_id = $1 returning 1),'
                    ' r as (delete from imports.import_runs where business_id = $1 returning 1)'
                    ' select (select count(*) from u), (select count(*) from r)'
                into n_uploads, n using b;
            counts := counts || jsonb_build_object('imports.uploads', n_uploads);
        elsif steps[i][1] = 'platform' and steps[i][2] = 'audit_log' then
            delete from platform.audit_log
            where business_id = b
              and action not in ('business.closing_started', 'business.closing_undone',
                                 'business.retention_offer_accepted');
            get diagnostics n = row_count;
        else
            execute 'delete from ' || quote_ident(steps[i][1]) || '.' || quote_ident(steps[i][2])
                    || ' where ' || quote_ident(steps[i][3]) || ' = $1' using b;
            get diagnostics n = row_count;
        end if;
        counts := counts || jsonb_build_object(steps[i][1] || '.' || steps[i][2], n);
    end loop;

    update identity.closure_requests set erased_at = now(), comment = null, phone = null where id = req_id;
    update identity.businesses set status = 'closed', closed_at = now(), name = null where id = b;
    perform set_config('erasure.business', '', true);
    return counts;
end
$$;
reset role;
revoke create on schema identity from erasure_owner;
