-- D-174: a business may round its invoice totals to the nearest rupee. Off for every business, old and new, until it
-- turns it on. Additive with a constant default: RLS and grants on business.profiles stay as they are. A change goes
-- through PATCH /profile, which bumps the version and writes the audit row like any other profile field.
alter table business.profiles
    add column round_off_total boolean not null default false;
