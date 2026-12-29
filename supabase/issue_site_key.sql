-- Replace the website below. Run as admin once per device. Store the returned code securely.
with input as materialized (
  select 'https://bia89khamthien.com' as website,
    replace(gen_random_uuid()::text||gen_random_uuid()::text,'-','') as token
), granted as (
  insert into studio_private.site_keys(key_hash,site)
  select sha256(convert_to(token,'UTF8')), website from input
  where exists(select from studio_private.projects where site=website)
  returning site
)
select site,token as sync_code from granted,input;
