-- The team metrics dashboards (D-194): one row per customer and business they own (or per customer with no business),
-- with what the dashboards count for the dates asked. The API filters and counts them (service/metrics.py); the page
-- never gets this function's rows, only counts and, after a click, a list of businesses.
--
-- Nothing unless the caller's role covers the 'numbers' area (identity.auth_staff_may): owner, marketing, product.
-- The owner's email only for a role that also covers 'emails' (owner, marketing). Company accounts and deleted logins
-- are left out; closed businesses too. From the activity log it reads only business, person, action and time, and
-- skips what company accounts and support access did. From invoices it reads only the business, kind and time.
--
-- p_from and p_to are India dates from the API's clock, p_to excluded. Activity days are India dates.
--   active_days         days in the range on which the person opened Kartaa (identity.usage_days) or the person or their
--                       business did anything in the activity log
--   channels            ways the person opened Kartaa in the months the range touches (identity.usage_months)
--   invoices            invoices issued in the range; returns_prepared: return files made in the range
--   first_value_at      the business's first invoice or first file upload, ever
--   first_prepared_at   first return files made, ever; first_filed_at: first return marked as filed, ever
--   status              the business's status: active or closing (closed businesses are left out)
--   actions             the kinds of action (names only) the person or business did in the range, for Feature use
--   active_months       months active in the 13 months up to p_to, for Retention
--   source_known        whether a sign-up source was kept (only sign-ups from 202612261530 on); source .. start:
--                       where the person came from at sign-up (identity.signup_sources, D-193)
grant create on schema identity to identity_auth;
set role identity_auth;

create function identity.auth_metrics_rows(p_from date, p_to date)
returns table (
    user_id uuid, business_id uuid, business_name text, kind text, email text,
    signed_up_at timestamptz, business_created_at timestamptz, last_active_at timestamptz,
    markets text[], channels text[], active_days date[],
    invoices bigint, returns_prepared bigint,
    first_value_at timestamptz, first_prepared_at timestamptz, first_filed_at timestamptz,
    status text, actions text[], active_months date[],
    source_known boolean, source text, medium text, campaign text, referrer text, start text
)
-- plpgsql, not sql: its body is read when it runs, so identity's migrations still apply without the other modules.
language plpgsql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
#variable_conflict use_column
declare
    lo timestamptz := (p_from::timestamp at time zone 'Asia/Kolkata');
    hi timestamptz := (p_to::timestamp at time zone 'Asia/Kolkata');
    see_emails boolean := identity.auth_staff_may('emails');
    months_lo date := (date_trunc('month', p_to - 1) - interval '12 months')::date;
begin
    if not identity.auth_staff_may('numbers') or p_to <= p_from or p_to - p_from > 400 then
        return;
    end if;
    return query
    with people as (
        select u.id, u.email, u.created_at from identity.users u
        where u.staff_role is null and u.cognito_sub not like 'deleted:%'
    ), owned as (
        select p.id as user_id, b.id as business_id, b.created_at, b.name, b.status,
               pr.trade_name, pr.legal_name, pr.invoicing_enabled, pr.marketplaces_answered_at
        from people p
        join identity.memberships m on m.user_id = p.id and m.role = 'owner' and m.status = 'active'
        join identity.businesses b on b.id = m.business_id and b.status <> 'closed'
        left join business.profiles pr on pr.business_id = b.id
    ), base as (
        select o.user_id, o.business_id, o.created_at as business_created_at, o.status,
               coalesce(nullif(o.trade_name, ''), nullif(o.legal_name, ''), o.name, 'A business') as business_name,
               case when not o.invoicing_enabled then 'gst'
                    when o.marketplaces_answered_at is null then 'not_set_up'
                    when exists (select 1 from business.marketplace_channels c
                                 where c.business_id = o.business_id and c.enabled) then 'both'
                    else 'invoices' end as kind
        from owned o
        union all
        select p.id, null, null, null::text, null, 'no_business' from people p
        where not exists (select 1 from identity.memberships m where m.user_id = p.id)
    ), acts as (
        select a.user_id, a.business_id, a.action, a.at
        from platform.audit_log a
        where a.support_grant_id is null
          and (a.user_id is null or a.user_id in (select id from people))
    )
    select b.user_id, b.business_id, b.business_name, b.kind,
           case when see_emails then p.email end,
           p.created_at, b.business_created_at,
           greatest(
               (select max(s.last_activity_at) from identity.sessions s where s.user_id = b.user_id),
               (select max(x.at) from acts x where x.user_id = b.user_id or x.business_id = b.business_id)
           ),
           coalesce((select array_agg(c.marketplace order by c.marketplace) from business.marketplace_channels c
                     where c.business_id = b.business_id and c.enabled), '{}'),
           coalesce((select array_agg(distinct m.channel) from identity.usage_months m
                     where m.user_id = b.user_id
                       and m.month >= date_trunc('month', p_from)::date and m.month < p_to), '{}'),
           coalesce((select array_agg(distinct d order by d) from (
                         select ud.day as d from identity.usage_days ud
                         where ud.user_id = b.user_id and ud.day >= p_from and ud.day < p_to
                         union
                         select (x.at at time zone 'Asia/Kolkata')::date from acts x
                         where (x.user_id = b.user_id or x.business_id = b.business_id) and x.at >= lo and x.at < hi
                     ) days), '{}'),
           (select count(*) from sales.documents sd
            where sd.business_id = b.business_id and sd.kind = 'invoice' and sd.finalized_at >= lo and sd.finalized_at < hi),
           (select count(*) from acts x
            where x.business_id = b.business_id and x.action = 'filing.period_files_made' and x.at >= lo and x.at < hi),
           least(
               (select min(sd.finalized_at) from sales.documents sd
                where sd.business_id = b.business_id and sd.kind = 'invoice'),
               (select min(x.at) from acts x
                where x.business_id = b.business_id
                  and (x.action like 'imports.%file_received' or x.action in ('imports.upload_received', 'imports.bundle_upload')))
           ),
           (select min(x.at) from acts x where x.business_id = b.business_id and x.action = 'filing.period_files_made'),
           (select min(x.at) from acts x
            where x.business_id = b.business_id and x.action in ('returns.filed', 'returns.filed_outside')),
           b.status,
           coalesce((select array_agg(distinct x.action) from acts x
                     where (x.user_id = b.user_id or x.business_id = b.business_id) and x.at >= lo and x.at < hi), '{}'),
           coalesce((select array_agg(distinct mo order by mo) from (
                         select date_trunc('month', ud.day)::date as mo from identity.usage_days ud
                         where ud.user_id = b.user_id and ud.day >= months_lo and ud.day < p_to
                         union
                         select date_trunc('month', (x.at at time zone 'Asia/Kolkata'))::date from acts x
                         where (x.user_id = b.user_id or x.business_id = b.business_id)
                           and x.at >= (months_lo::timestamp at time zone 'Asia/Kolkata') and x.at < hi
                     ) months), '{}'),
           ss.user_id is not null, ss.source, ss.medium, ss.campaign, ss.referrer, ss.start
    from base b
    join people p on p.id = b.user_id
    left join identity.signup_sources ss on ss.user_id = b.user_id;
end $$;

revoke all on function identity.auth_metrics_rows(date, date) from public;
grant execute on function identity.auth_metrics_rows(date, date) to app_rw;

reset role;
revoke create on schema identity from identity_auth;
