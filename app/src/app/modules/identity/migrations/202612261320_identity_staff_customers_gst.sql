-- The internal Customers page (D-187) gets its fourth group now that a business can turn its own invoicing off (D-186):
--   gst          GST returns only: invoicing is off, whether or not it has said where it sells
-- The other kinds, who may call it and what it returns stay as in 202612261220.
grant create on schema identity to identity_auth;
set role identity_auth;

create or replace function identity.auth_staff_customers()
returns table (user_id uuid, business_id uuid, kind text, joined_at timestamptz, email text)
-- plpgsql, not sql: its body is read when it runs, so identity's migrations still apply without business's tables.
language plpgsql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
begin
    return query with caller as (
        select identity.auth_staff_may('numbers') as numbers, identity.auth_staff_may('emails') as emails
    ), people as (
        select u.id, u.email, u.created_at from identity.users u
        where u.staff_role is null and u.cognito_sub not like 'deleted:%' and (select numbers from caller)
    )
    select p.id, b.id,
           case when not pr.invoicing_enabled then 'gst'
                when pr.marketplaces_answered_at is null then 'not_set_up'
                when exists (select 1 from business.marketplace_channels c where c.business_id = b.id and c.enabled)
                    then 'both'
                else 'invoices' end,
           b.created_at, case when (select emails from caller) then p.email end
    from people p
    join identity.memberships m on m.user_id = p.id and m.role = 'owner' and m.status = 'active'
    join identity.businesses b on b.id = m.business_id and b.status <> 'closed'
    left join business.profiles pr on pr.business_id = b.id
    union all
    select p.id, null, 'no_business', p.created_at, case when (select emails from caller) then p.email end
    from people p
    where not exists (select 1 from identity.memberships m where m.user_id = p.id);
end $$;

reset role;
revoke create on schema identity from identity_auth;
