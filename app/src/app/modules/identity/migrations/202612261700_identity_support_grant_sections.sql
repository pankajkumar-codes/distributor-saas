-- D-195: the owner chooses what support can see (issue #840).
--
-- A grant now names the sections of the business it covers (platform_common.support_access holds the same list). Access
-- given before this has none, so it opens nothing until the owner chooses: the narrow side. No row changes otherwise.
alter table identity.support_grants
    add column sections text[] not null default '{}'
        check (sections <@ array['customers', 'products', 'invoices', 'purchases', 'uploads', 'returns', 'settings']);

-- The policies on support_grants hide it from support, so what a grant covers is read through a definer function, for a
-- company account and an active grant only. auth_resolve keeps its columns: adding one would mean dropping it first.
grant create on schema identity to identity_auth;
set role identity_auth;

create function identity.auth_support_grant_sections(p_grant uuid, p_sub text) returns text[]
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select g.sections
    from identity.support_grants g
    join identity.users u on u.cognito_sub = p_sub and u.is_support
    where g.id = p_grant and g.revoked_at is null and now() between g.starts_at and g.expires_at
$$;
revoke all on function identity.auth_support_grant_sections(uuid, text) from public;
grant execute on function identity.auth_support_grant_sections(uuid, text) to app_rw;

reset role;
revoke create on schema identity from identity_auth;
