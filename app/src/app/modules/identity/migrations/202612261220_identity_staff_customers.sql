-- Customers for the internal Customers page (D-187): one row per owner of an open business, and one per person who
-- signed up and has no business yet. Company accounts and deleted logins are left out. No name, GSTIN or figure.
--
-- kind, from what the business has set:
--   no_business  signed up, no business yet
--   not_set_up   a business that hasn't said where it sells
--   invoices     invoices only: it sells nowhere it brings reports from
--   both         invoices and GST returns
-- A person can own several businesses, so one email can be in more than one kind.
--
-- The email is null unless the caller's role covers customer emails, and nothing comes back unless it covers numbers.
grant create on schema identity to identity_auth;
set role identity_auth;

create function identity.auth_staff_customers()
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
           case when pr.marketplaces_answered_at is null then 'not_set_up'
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

-- Everyone with a customer login, people who only work in someone else's business included.
create function identity.auth_staff_people() returns bigint
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select count(*) from identity.users
    where staff_role is null and cognito_sub not like 'deleted:%' and identity.auth_staff_may('numbers')
$$;
revoke all on function identity.auth_staff_customers(), identity.auth_staff_people() from public;
grant execute on function identity.auth_staff_customers(), identity.auth_staff_people() to app_rw;

reset role;
revoke create on schema identity from identity_auth;
