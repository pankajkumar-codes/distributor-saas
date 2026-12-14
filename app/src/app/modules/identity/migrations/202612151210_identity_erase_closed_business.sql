-- Erasing a closed business on day 30 (issue #699 part 3, D-160). Pankaj 2026-12-14: the erase runs on day 30 with
-- no approval from our team, and everything goes, invoices and filed returns included (not kept 72 months).
--
-- identity.erase_closed_business(b) deletes every row of business b in one transaction, or nothing:
-- - it refuses unless b has an open closure request (not undone, not erased) whose erase_after has passed, and b
--   is still 'closing'; so even called by app_rw it can only erase what its owner asked to erase 30 days ago;
-- - it is owned by erasure_owner (NOLOGIN), which can see and delete a tenant table's rows only while
--   erasure.business names their business (the 202612151200_*_erasure files); the setting is set here for
--   this transaction only and cleared before it returns;
-- - children go before parents, in the order below; imports.uploads and imports.import_runs point at each other,
--   so they go in one statement (their foreign keys are checked at its end);
-- - kept: the identity.businesses row (status 'closed', closed_at, name cleared), the closure request (reasons and
--   dates; the comment and phone cleared, erased_at set), and the audit rows of the closing itself (started,
--   undone, offer taken). Those hold no customer, invoice or return data. The worker adds a business.erased
--   audit row in the same transaction. The owner's and members' logins stay (part 4 deletes a login);
-- - returns jsonb {"<schema>.<table>": rows deleted, ...}.
-- Files in S3 are deleted by the worker before it calls this (app/account/closure.py).
--
-- tests/isolation and app/tests check that every table with a business_id is either in this list or kept
-- above, so a table added later fails CI until it is added here.

grant select (id, business_id, erase_after, undone_at, erased_at), update (erased_at, comment, phone)
    on identity.closure_requests to erasure_owner;
create policy erasure_select on identity.closure_requests for select to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text);
create policy erasure_update on identity.closure_requests for update to erasure_owner
    using (current_setting('erasure.business', true) = business_id::text)
    with check (current_setting('erasure.business', true) = business_id::text);
grant select (id, status), update (name, status, closed_at) on identity.businesses to erasure_owner;
create policy erasure_select on identity.businesses for select to erasure_owner
    using (current_setting('erasure.business', true) = id::text);
create policy erasure_update on identity.businesses for update to erasure_owner
    using (current_setting('erasure.business', true) = id::text)
    with check (current_setting('erasure.business', true) = id::text and status = 'closed');

create function identity.erase_closed_business(b uuid) returns jsonb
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
        ['imports', 'bundle_choices', 'business_id'],
        ['imports', 'bundle_uploads', 'business_id'],
        ['imports', 'bundle_files', 'business_id'],
        ['imports', 'bundles', 'business_id'],
        ['imports', 'document_lines', 'business_id'],
        ['imports', 'documents', 'business_id'],
        ['imports', 'gstr2b_records', 'business_id'],
        ['imports', 'gstr2b_files', 'business_id'],
        ['imports', 'row_resolutions', 'business_id'],
        ['imports', 'import_rows', 'business_id'],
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

-- The RDS master may hand a function only to a role with CREATE on its schema; the right is lent for this
-- statement and taken back (as in 202610262040).
grant create on schema identity to erasure_owner;
alter function identity.erase_closed_business(uuid) owner to erasure_owner;
revoke create on schema identity from erasure_owner;
revoke all on function identity.erase_closed_business(uuid) from public;
grant execute on function identity.erase_closed_business(uuid) to app_rw;

-- The daily worker task's one read across businesses (as auth_due_reminder_owners, D-143): open closure requests
-- due for the 7-day reminder or the erase, as IDs and times only.
grant select (id, business_id, requested_by, erase_after, reminded_at, undone_at, erased_at)
    on identity.closure_requests to identity_auth;
create policy closure_auth_read on identity.closure_requests for select to identity_auth using (true);
create function identity.auth_closures_due(remind_before interval)
returns table (request_id uuid, business_id uuid, owner_id uuid, erase_after timestamptz, reminded boolean)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select r.id, r.business_id, r.requested_by, r.erase_after, r.reminded_at is not null
    from identity.closure_requests r
    join identity.businesses x on x.id = r.business_id
    where r.undone_at is null and r.erased_at is null and x.status = 'closing'
      and r.erase_after - remind_before <= now()
    order by r.erase_after, r.id
$$;
grant create on schema identity to identity_auth;
alter function identity.auth_closures_due(interval) owner to identity_auth;
revoke create on schema identity from identity_auth;
revoke all on function identity.auth_closures_due(interval) from public;
grant execute on function identity.auth_closures_due(interval) to app_rw;
