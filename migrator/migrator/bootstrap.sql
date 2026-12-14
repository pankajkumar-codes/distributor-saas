-- Cluster-wide roles of the approved design (LLD-0 §4.1 [RM4-6], build-readiness 2.8).
-- Runs as the master user on every migrator run, before and after the ledger files, so it
-- must stay idempotent: roles are only created when missing, and every other statement
-- is naturally repeatable. It is not a ledger file and is not checksummed.
--
-- Login roles authenticate with IAM on RDS (rds_iam); NOLOGIN roles only own objects or
-- are reached with SET ROLE. None of them may bypass RLS (QA role guards, build-readiness 2.6).
-- On RDS this runs as the master user, which is rds_superuser but not a superuser, so it
-- never names SUPERUSER, BYPASSRLS or REPLICATION in ALTER ROLE.
-- The owner of platform.support_grant_active is identity_auth (decided 2026-10-25,
-- build-readiness 2.8 and the LLD-0 erratum), so it needs no role of its own here.

do $$
declare
    r record;
    a pg_roles%rowtype;
begin
    for r in
        select * from (values
            ('app_owner', false),        -- owns every schema, table, view and function (LLD-0 §4.1)
            ('app_rw', true),            -- API and worker Lambdas
            ('app_ro', false),           -- SET LOCAL ROLE in read-only units of work (L0-7)
            ('app_retention', true),     -- daily retention job only
            ('retention_owner', false),  -- owns retention.* definer functions (RM4-1)
            ('platform_ops', false),     -- owns outbox/jobs definer functions (RM4-2; LLD-5, LLD-6 reuse it)
            ('identity_auth', false),    -- owns identity.auth_* definer functions (LLD-1 L1-3)
            ('share_ops', false),        -- owns sales.open_share (LLD-4 L4-7)
            ('erasure_owner', false)     -- owns identity.erase_closed_business (issue #699 part 3)
        ) as t(name, login)
    loop
        if not exists (select from pg_roles where rolname = r.name) then
            execute format('create role %I %s', r.name, case when r.login then 'login' else 'nologin' end);
        end if;
        select * into a from pg_roles where rolname = r.name;
        -- Only a real superuser may change these, and the RDS master is not one. A design
        -- role that has gained one of them is an incident for a person, not a repair.
        if a.rolsuper or a.rolbypassrls or a.rolreplication then
            raise exception 'role % has superuser, bypassrls or replication; refusing to continue', r.name
                using errcode = 'insufficient_privilege';
        end if;
        -- The rest a CREATEROLE master may set on roles it administers. Alter only what is wrong.
        if a.rolcanlogin <> r.login then
            execute format('alter role %I %s', r.name, case when r.login then 'login' else 'nologin' end);
        end if;
        if a.rolcreatedb or a.rolcreaterole then
            execute format('alter role %I nocreatedb nocreaterole', r.name);
        end if;
    end loop;

    -- The migrator reaches app_owner with SET ROLE but doesn't hold its rights by default.
    execute format('grant app_owner to %I with set true, inherit false', current_user);
    execute format('grant create on database %I to app_owner', current_database());
    -- identity_auth owns identity's definer functions; ALTER ... OWNER TO needs SET on it.
    execute format('grant identity_auth to %I with set true, inherit false', current_user);
    -- platform_ops owns the outbox and job definer functions (LLD-0 §4.1 [RM4-2]); same reason.
    execute format('grant platform_ops to %I with set true, inherit false', current_user);
    -- retention_owner owns the retention.* definer functions (LLD-0 §4.4 [RM4-1]); same reason.
    execute format('grant retention_owner to %I with set true, inherit false', current_user);
    -- erasure_owner owns identity.erase_closed_business (issue #699 part 3); same reason.
    execute format('grant erasure_owner to %I with set true, inherit false', current_user);

    -- Read-only units of work SET LOCAL ROLE app_ro (L0-7); app_rw doesn't inherit its grants.
    grant app_ro to app_rw with set true, inherit false;

    -- RDS provides rds_iam; plain PostgreSQL (CI, local) does not.
    if exists (select from pg_roles where rolname = 'rds_iam') then
        grant rds_iam to app_rw, app_retention;
    end if;

    -- Bridge to the legacy identity roles (L0-5). The grandfathered files create them,
    -- so on a fresh database they appear only after the ledger; hence the second run.
    for r in select rolname from pg_roles where rolname in ('svc_identity', 'tenant_auth') loop
        execute format('grant %I to app_rw with inherit true', r.rolname);
    end loop;
end $$;
