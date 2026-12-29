-- Jobs that wait are sent again (#945, D-221). The sweep of 202610270500 resends a message that was never sent. It never
-- saw a job whose message was sent and then came to nothing: its worker could not reach the database, or died. Such a job
-- waited for SQS alone, for 16 minutes or for good.
--
-- `resend_jobs` marks and returns the jobs to send again. A second message is harmless: claim_job gives the job to one of
-- them. The gap doubles each time, so a long queue is not flooded, and a job older than a week is left alone.

alter table platform.jobs add column resent_at timestamptz;

create index jobs_unfinished on platform.jobs (created_at) where status in ('queued', 'running', 'failed_retryable');

create function platform.resend_jobs(max_rows int)
returns table (job_id uuid, business_id uuid)
language sql volatile security definer set search_path = pg_catalog, platform, pg_temp as $$
    update platform.jobs j
    set resent_at = now()
    where j.id in (
        select s.id
        from platform.jobs s
        where s.status in ('queued', 'running', 'failed_retryable')
          and s.created_at > now() - interval '7 days'
          and case s.status
              -- never claimed: after 2 minutes, then 4, 8, 16
              when 'queued' then now() - coalesce(s.resent_at, s.created_at)
                  >= greatest(interval '2 minutes', coalesce(s.resent_at, s.created_at) - s.created_at)
              -- failed and worth another try: 2 minutes after the first failure, then 8, 18, 32
              when 'failed_retryable' then now() - greatest(s.updated_at, coalesce(s.resent_at, s.updated_at))
                  >= make_interval(mins => 2 * s.attempt * s.attempt)
              -- its worker died: once the lease has run out
              else s.lease_until < now()
                  and (s.resent_at is null or s.resent_at < s.lease_until or s.resent_at <= now() - interval '10 minutes')
              end
        order by s.created_at
        limit greatest(least(max_rows, 500), 0)
        for update skip locked)
    returning j.id, j.business_id
$$;

-- As in 202610270500: the right to create is lent for the change of owner and taken back.
grant create on schema platform to platform_ops;
alter function platform.resend_jobs(int) owner to platform_ops;
revoke create on schema platform from platform_ops;
revoke all on function platform.resend_jobs(int) from public;
grant execute on function platform.resend_jobs(int) to app_rw;
