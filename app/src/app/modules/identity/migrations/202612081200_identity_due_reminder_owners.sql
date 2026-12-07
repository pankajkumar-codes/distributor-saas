-- Due-date reminder emails (issue #616, D-143). The daily worker task visits every business whose owners may get a
-- reminder, and everything after that runs in that business's own unit of work under row-level security. This
-- function is the one cross-business read: the active owners of the active businesses, as IDs only (the same rule as
-- platform.sweep_outbox, §4.5), never a name or an email. The worker then reads the owner's own email under
-- users_self, with the owner as app.user_id. Support users are left out: they own nothing a reminder is for.
create function identity.auth_due_reminder_owners() returns table (business_id uuid, user_id uuid)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select m.business_id, m.user_id
    from identity.memberships m
    join identity.businesses b on b.id = m.business_id
    join identity.users u on u.id = m.user_id
    where m.role = 'owner' and m.status = 'active' and b.status = 'active' and not u.is_support
    order by m.business_id, m.user_id
$$;
-- The RDS master may hand a function only to a role with CREATE on its schema; the
-- right is lent for this statement and taken back (as in 202610262040).
grant create on schema identity to identity_auth;
alter function identity.auth_due_reminder_owners() owner to identity_auth;
revoke create on schema identity from identity_auth;
revoke all on function identity.auth_due_reminder_owners() from public;
grant execute on function identity.auth_due_reminder_owners() to app_rw;
