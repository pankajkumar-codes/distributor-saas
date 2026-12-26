-- The team metrics dashboards (D-196), the parts that are not about one customer:
--
-- identity.site_visits: a count per India date, public page, sending site (host name only, '' when none or our own) and
--   kind of device (phone or computer). No person, no IP, no cookie, no User-Agent. The landing page and the app's
--   public pages (sign-in, sign-up) report one visit per page load to POST /api/v1/auth/visit, which writes through
--   identity.auth_count_visit. Rows older than 25 months are pruned when a day's first row is written. A day keeps at
--   most 200 distinct sending sites; after that, new ones are counted as 'other', so the table cannot grow without
--   bound however many addresses send visits.
-- identity.auth_metrics_counts: visits and sign-up steps (202612261530) added up for a date range, for the numbers roles.
-- identity.auth_metrics_support: support requests by topic for a date range, for the numbers roles and support.
create table identity.site_visits (
    day date not null,
    page text not null check (page in ('/', '/signup', '/signin', '/help', '/privacy', '/terms')),
    referrer text not null check (referrer in ('', 'other') or (referrer ~ '^[a-z0-9]([a-z0-9-]{0,62}\.)+[a-z]{2,24}$' and length(referrer) <= 253)),
    device text not null check (device in ('phone', 'computer')),
    n integer not null check (n >= 0),
    primary key (day, page, referrer, device)
);

alter table identity.site_visits enable row level security;
alter table identity.site_visits force row level security;
create policy site_visits_auth on identity.site_visits to identity_auth using (true) with check (true);
grant select, insert, update, delete on identity.site_visits to identity_auth;

grant create on schema identity to identity_auth;
set role identity_auth;

-- One more visit. `p_day` is the API's India date (Clock.today()).
create function identity.auth_count_visit(p_day date, p_page text, p_referrer text, p_device text) returns void
language plpgsql volatile security definer set search_path = pg_catalog, identity, pg_temp as $$
declare
    fresh boolean;
    site text := coalesce(p_referrer, '');
begin
    if site not in ('', 'other')
       and not exists (select 1 from identity.site_visits v where v.day = p_day and v.referrer = site)
       and (select count(distinct v.referrer) from identity.site_visits v
            where v.day = p_day and v.referrer not in ('', 'other')) >= 200 then
        site := 'other';  -- this day already names 200 sites
    end if;
    insert into identity.site_visits (day, page, referrer, device, n)
    values (p_day, p_page, site, p_device, 1)
    on conflict (day, page, referrer, device) do update set n = identity.site_visits.n + 1
    returning (xmax = 0) into fresh;
    if fresh then  -- a new row, not a +1: a cheap moment to drop old days
        delete from identity.site_visits where day < (p_day - interval '25 months')::date;
    end if;
end $$;

-- kind 'page' | 'referrer' | 'device' (visits), 'step' (sign-up steps); key is the page, site, device or step.
create function identity.auth_metrics_counts(p_from date, p_to date)
returns table (kind text, key text, n bigint)
language plpgsql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
#variable_conflict use_column
begin
    if not identity.auth_staff_may('numbers') or p_to <= p_from or p_to - p_from > 400 then
        return;
    end if;
    return query
    select 'page'::text, v.page, sum(v.n)::bigint from identity.site_visits v
    where v.day >= p_from and v.day < p_to group by v.page
    union all
    select 'referrer', v.referrer, sum(v.n)::bigint from identity.site_visits v
    where v.day >= p_from and v.day < p_to group by v.referrer
    union all
    select 'device', v.device, sum(v.n)::bigint from identity.site_visits v
    where v.day >= p_from and v.day < p_to group by v.device
    union all
    select 'step', s.step, sum(s.n)::bigint from identity.signup_steps s
    where s.day >= p_from and s.day < p_to group by s.step;
end $$;

-- Per topic: requests opened in the range, closed in the range, open now (whenever opened), and for those opened in
-- the range the median hours to our first reply (null while none has one). Never a subject, message or business.
create function identity.auth_metrics_support(p_from date, p_to date)
returns table (category text, category_label text, opened bigint, closed bigint, open_now bigint,
               median_hours_to_reply numeric)
language plpgsql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
#variable_conflict use_column
declare
    lo timestamptz := (p_from::timestamp at time zone 'Asia/Kolkata');
    hi timestamptz := (p_to::timestamp at time zone 'Asia/Kolkata');
begin
    if not (identity.auth_staff_may('numbers') or identity.auth_staff_may('support'))
       or p_to <= p_from or p_to - p_from > 400 then
        return;
    end if;
    return query
    with r as (
        select q.id, q.category::text as category, q.category_label::text as label, q.status, q.created_at, q.closed_at,
               (select min(m.created_at) from identity.support_request_messages m
                where m.request_id = q.id and m.author = 'staff') as first_reply
        from identity.support_requests q
    )
    select r.category, max(r.label),
           count(*) filter (where r.created_at >= lo and r.created_at < hi),
           count(*) filter (where r.closed_at >= lo and r.closed_at < hi),
           count(*) filter (where r.status <> 'closed'),
           round((percentile_cont(0.5) within group (order by extract(epoch from r.first_reply - r.created_at) / 3600)
                  filter (where r.created_at >= lo and r.created_at < hi and r.first_reply is not null))::numeric, 1)
    from r
    group by r.category
    order by 3 desc, 1;
end $$;

reset role;
revoke create on schema identity from identity_auth;

revoke all on function identity.auth_count_visit(date, text, text, text) from public;
revoke all on function identity.auth_metrics_counts(date, date) from public;
revoke all on function identity.auth_metrics_support(date, date) from public;
grant execute on function identity.auth_count_visit(date, text, text, text) to app_rw;
grant execute on function identity.auth_metrics_counts(date, date) to app_rw;
grant execute on function identity.auth_metrics_support(date, date) to app_rw;
