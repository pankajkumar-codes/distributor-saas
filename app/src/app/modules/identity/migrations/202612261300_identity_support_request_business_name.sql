-- Support staff and the reply email showed "A business" for every request (#822).
--
-- The staff functions read identity.businesses.name, but a business made through POST /b has no name there: its names
-- live in business.profiles. The request now keeps the display name as it was when the request was raised, as support
-- access does (202611181800), and the functions return that. A new nullable column with a length check: no row changes,
-- and a request made before this shows the plain fallback.
alter table identity.support_requests
    add column business_name varchar(200) check (business_name is null or char_length(business_name) >= 1);

grant create on schema identity to identity_auth;
set role identity_auth;

create or replace function identity.support_inbox(p_status text, p_before_at timestamptz, p_before_id uuid, p_limit int)
returns table (id uuid, business_id uuid, business_name text, category text, category_label text, subject text,
               status text, created_at timestamptz, last_message_at timestamptz, last_author text)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select r.id, r.business_id, coalesce(r.business_name, b.name, 'A business')::text, r.category::text,
           r.category_label::text, r.subject::text, r.status, r.created_at, r.last_message_at, r.last_author
    from identity.support_requests r
    join identity.businesses b on b.id = r.business_id
    where identity.auth_support_caller() is not null
      and (p_status is null or r.status = p_status)
      and (p_before_at is null or (r.last_message_at, r.id) < (p_before_at, p_before_id))
    order by r.last_message_at desc, r.id desc
    limit least(greatest(coalesce(p_limit, 50), 1), 200)
$$;

create or replace function identity.support_request_for_staff(p_id uuid)
returns table (id uuid, business_id uuid, business_name text, requester_email text, category text,
               category_label text, subject text, status text, created_at timestamptz, last_message_at timestamptz,
               last_author text, closed_at timestamptz)
language sql stable security definer set search_path = pg_catalog, identity, pg_temp as $$
    select r.id, r.business_id, coalesce(r.business_name, b.name, 'A business')::text, u.email::text,
           r.category::text, r.category_label::text, r.subject::text, r.status, r.created_at, r.last_message_at,
           r.last_author, r.closed_at
    from identity.support_requests r
    join identity.businesses b on b.id = r.business_id
    left join identity.users u on u.id = r.created_by
    where identity.auth_support_caller() is not null and r.id = p_id
$$;

reset role;
revoke create on schema identity from identity_auth;
