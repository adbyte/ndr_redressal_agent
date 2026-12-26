-- Run as project owner after enabling Cron, pg_net and Vault.
-- Add ndr_api_origin and ndr_scheduler_token through Vault first.
do $$
begin
  if not exists (select 1 from vault.decrypted_secrets where name='ndr_api_origin'
      and decrypted_secret ~ '^https://[a-z0-9-]+\.vercel\.app$')
    or not exists (select 1 from vault.decrypted_secrets where name='ndr_scheduler_token'
      and length(decrypted_secret) >= 24) then
    raise exception 'Check NDR Vault entries before scheduling';
  end if;
end $$;

select cron.schedule('ndr-worker', '*/5 * * * *', $job$
  select net.http_post(
    url := (select decrypted_secret from vault.decrypted_secrets
            where name='ndr_api_origin') || '/internal/worker/tick',
    headers := jsonb_build_object('Authorization', 'Bearer ' ||
      (select decrypted_secret from vault.decrypted_secrets where name='ndr_scheduler_token')),
    body := '{}'::jsonb,
    timeout_milliseconds := 180000
  );
$job$);
-- Stop with SELECT cron.unschedule('ndr-worker');
