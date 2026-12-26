-- The team metrics dashboards (D-196, #849): who has agreed to tips and offers (D-192, #838). Additive only.
--
-- identity.users.tips_opt_in is the only thing a tips-and-offers list may go by. The source shown beside it comes from
-- the proof: the newest identity.consents row of kind 'tips' with agreed = true ('signup', 'settings' or 'ask').
-- A 'no' row is an answer, not a yes, so it is never counted.
--
-- identity_auth may read only the consent columns that say who, what, yes or no, where and when; never the wording.
grant select (user_id, kind, agreed, source, created_at) on identity.consents to identity_auth;
create policy consents_staff_metrics on identity.consents for select to identity_auth
    using (identity.auth_staff_may('numbers'));

grant create on schema identity to identity_auth;
set role identity_auth;

-- One row per customer login (company accounts and deleted logins left out): agreed now, and where that yes was given.
create function identity.auth_metrics_tips()
returns table (user_id uuid, tips_opt_in boolean, source text)
language plpgsql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
#variable_conflict use_column
begin
    if not identity.auth_staff_may('numbers') then
        return;
    end if;
    return query
    select u.id, u.tips_opt_in,
           case when u.tips_opt_in then (
               select c.source from identity.consents c
               where c.user_id = u.id and c.kind = 'tips' and c.agreed
               order by c.created_at desc limit 1
           ) end
    from identity.users u
    where u.staff_role is null and u.cognito_sub not like 'deleted:%';
end $$;

revoke all on function identity.auth_metrics_tips() from public;
grant execute on function identity.auth_metrics_tips() to app_rw;

reset role;
revoke create on schema identity from identity_auth;
