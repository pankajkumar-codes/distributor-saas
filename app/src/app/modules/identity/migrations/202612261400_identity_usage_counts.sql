-- How customers open Kartaa, counted for the team area's Customers page (issue #825, D-184, D-187). Additive only.
--
-- identity.auth_usage_counts returns counts per month from identity.usage_months (202612260900), newest first, and
-- nothing unless the caller's role covers the 'numbers' area (identity.auth_staff_may). Counts only, never who.
-- Company accounts (staff_role set) and deleted logins are left out.
--   dimension 'all'     bucket 'all'                         different people that month
--   dimension 'channel' bucket computer_browser|phone_browser|installed|android_app
--   dimension 'os'      bucket android|ios|windows|mac|other
--   dimension 'ways'    bucket '1' | '2+'                    people who used one way that month, or more than one
-- A person who used two ways, or two kinds of device, is in each of them, so a dimension can add up to more than 'all'.
grant create on schema identity to identity_auth;
set role identity_auth;

create function identity.auth_usage_counts(p_months int)
returns table (month date, dimension text, bucket text, people bigint)
language plpgsql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
#variable_conflict use_column
begin
    if not identity.auth_staff_may('numbers') then
        return;
    end if;
    return query
    with r as (
        select x.month, x.user_id, x.channel, x.os
        from identity.usage_months x
        join identity.users u on u.id = x.user_id
        where u.staff_role is null and u.cognito_sub not like 'deleted:%'
          and x.month >= (date_trunc('month', now())
                          - make_interval(months => greatest(least(p_months, 24), 1) - 1))::date
    ), ways as (
        select r.month, r.user_id, count(distinct r.channel) as n from r group by r.month, r.user_id
    )
    select r.month, 'all'::text, 'all'::text, count(distinct r.user_id) from r group by r.month
    union all
    select r.month, 'channel', r.channel, count(distinct r.user_id) from r group by r.month, r.channel
    union all
    select r.month, 'os', r.os, count(distinct r.user_id) from r group by r.month, r.os
    union all
    select w.month, 'ways', case when w.n > 1 then '2+' else '1' end, count(*) from ways w
    group by w.month, case when w.n > 1 then '2+' else '1' end
    order by 1 desc, 2, 3;
end $$;

revoke all on function identity.auth_usage_counts(int) from public;
grant execute on function identity.auth_usage_counts(int) to app_rw;

reset role;
revoke create on schema identity from identity_auth;
