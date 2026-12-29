-- Run once in Supabase SQL Editor. Save the one-time sync_code returned below.
begin;
create schema if not exists studio_private;
revoke all on schema studio_private from public, anon, authenticated;
create table if not exists studio_private.projects (
  id text primary key, key_hash bytea, updated_at timestamptz default now()
);
alter table studio_private.projects
  add column if not exists catalogue jsonb,
  add column if not exists version text,
  add column if not exists label text,
  add column if not exists site text;
insert into storage.buckets(id,name,public,file_size_limit)
  values('catalogue-assets','catalogue-assets',false,6291456)
  on conflict(id) do nothing;
do $$ begin
  if exists(select 1 from storage.buckets where id='catalogue-assets' and public) then
    raise exception 'Expected private catalogue-assets bucket';
  end if;
end $$;
create table if not exists studio_private.products (
  project_id text references studio_private.projects(id),
  sku text, revision bigint not null, payload jsonb not null,
  updated_at timestamptz default now(), primary key(project_id, sku)
);
create table if not exists studio_private.writers (
  project_id text, sku text, owner_id text not null, expires timestamptz not null,
  primary key(project_id,sku)
);
alter table studio_private.writers add column if not exists repairing boolean not null default false;
create table if not exists studio_private.site_keys (
  key_hash bytea primary key, site text not null, enabled boolean not null default true
);
revoke all on all tables in schema studio_private from public, anon, authenticated;

create or replace function public.catalogue_sync(p_key text, p_project text, p_op text, p_data jsonb)
returns jsonb language plpgsql security definer set search_path = '' as $$
declare
  item jsonb;
  rev bigint;
  result jsonb := '{}';
  code text;
  tenant text;
  token_hash bytea := sha256(convert_to(p_key,'UTF8'));
  legacy boolean := false;
begin
  if not exists(select from studio_private.projects where id='' and key_hash=token_hash) then
    if to_regclass('studio_private.client_builds') is not null then
      execute 'select exists(select from studio_private.client_builds where enabled and key_hash=$1)'
        into legacy using token_hash;
    end if;
    if not legacy then
      select site into tenant from studio_private.site_keys where key_hash=token_hash and enabled;
      if tenant is null then raise insufficient_privilege using message='Invalid sync code'; end if;
    end if;
  end if;
  if p_project is null or p_project !~ '^[a-f0-9]{64}$' then raise exception 'Invalid project'; end if;
  if tenant is not null and p_op <> 'projects' then
    if p_op='ping' then
      return jsonb_build_object('ok',exists(
        select from studio_private.projects p where p.site=tenant and
        (p.id=p_project or p.catalogue @> jsonb_build_array(jsonb_build_object('image',p_project)))));
    end if;
    if p_op not in ('download','list','claim','release','get','put')
      or not exists(select from studio_private.projects p where p.id=p_project and p.site=tenant)
      then raise insufficient_privilege using message='Channel access denied'; end if;
  end if;
  if p_op='ping' then return '{"ok":true}'; end if;
  if p_op='assets' then
    if jsonb_array_length(p_data)>200 then raise exception 'Too many assets'; end if;
    select jsonb_object_agg(name,true) into result from storage.objects
      where bucket_id='catalogue-assets' and name in (select jsonb_array_elements_text(p_data));
    return coalesce(result,'{}');
  end if;
  if p_op='projects' then
    select jsonb_object_agg(id,jsonb_build_object('name',label,'site',site,'version',version,
        'count',jsonb_array_length(catalogue),'updated',updated_at,
        'writing',coalesce((select jsonb_object_agg(w.sku,w.repairing)
           from studio_private.writers w where w.project_id=p.id and w.expires>now()),'{}'::jsonb))) into result
      from studio_private.projects p where catalogue is not null and (tenant is null or site=tenant);
    return coalesce(result,'{}');
  end if;
  if p_op='download' then
    select jsonb_build_object('rows',catalogue,'version',version,'name',label,'site',site)
      into result from studio_private.projects where id=p_project and catalogue is not null;
    return coalesce(result,'{}');
  end if;
  if p_op='upload' then
    if coalesce(jsonb_typeof(p_data->'rows'),'') <> 'array'
      or jsonb_array_length(p_data->'rows') not between 1 and 10000
      or octet_length(p_data::text)>13000000
      or coalesce(length(trim(p_data->>'name')),0) not between 1 and 200
      or coalesce(length(trim(p_data->>'site')),0) not between 1 and 300
      or coalesce(p_data->>'version','') !~ '^[a-f0-9]{64}$'
      then raise exception 'Invalid catalogue'; end if;
    if exists(select 1 from jsonb_array_elements(p_data->'rows') as r
        where r->>'image' is not null and not exists(select 1 from storage.objects o
           where o.bucket_id='catalogue-assets' and o.name=r->>'image'))
      then raise exception 'Missing assets'; end if;
    insert into studio_private.projects(id) values(p_project) on conflict do nothing;
    update studio_private.projects set catalogue=p_data->'rows',label=p_data->>'name',
      site=p_data->>'site',version=p_data->>'version',updated_at=now()
      where id=p_project and (version=p_data->>'version' or coalesce(version,'')=p_data->>'base')
        and (site is null or (site=p_data->>'site' and label=p_data->>'name'));
    return jsonb_build_object('ok',found);
  end if;
  if p_op='list' then
    select jsonb_object_agg(sku,revision) into result from studio_private.products where project_id=p_project;
    return coalesce(result,'{}');
  end if;
  if p_op in ('claim','release') then
    code := p_data->>'sku';
    if coalesce(length(trim(code)),0) not between 1 and 200
       or coalesce(p_data->>'owner','') !~ '^[a-f0-9]{32}$' then raise exception 'Invalid writer'; end if;
    perform pg_advisory_xact_lock(hashtextextended(p_project||code,0));
    if p_op='release' then
      delete from studio_private.writers where project_id=p_project and sku=code and owner_id=p_data->>'owner';
      return '{"ok":true}';
    end if;
    select revision into rev from studio_private.products where project_id=p_project and sku=code;
    if coalesce(rev,0) is distinct from (p_data->>'base')::bigint then
      return '{"ok":false,"stale":true}';
    end if;
    insert into studio_private.writers as w values(p_project,code,p_data->>'owner',now()+interval '4 minutes',coalesce((p_data->>'repairing')::boolean,false))
      on conflict(project_id,sku) do update set owner_id=excluded.owner_id,expires=excluded.expires,repairing=excluded.repairing
      where w.expires<now() or w.owner_id=excluded.owner_id;
    return jsonb_build_object('ok',found);
  end if;
  if jsonb_array_length(p_data)>20 then raise exception 'Batch too large'; end if;
  if p_op='get' then
    select jsonb_object_agg(sku,jsonb_build_array(revision,payload)) into result
    from studio_private.products where project_id=p_project and p_data ? sku;
    return coalesce(result,'{}');
  end if;
  if p_op <> 'put' or p_op is null then raise exception 'Invalid operation'; end if;
  insert into studio_private.projects(id) values(p_project)
    on conflict(id) do update set updated_at=now();
  for item in select value from jsonb_array_elements(p_data) loop
    code := item->>'sku';
    if code is null or length(trim(code)) not between 1 and 200 or
       coalesce(length(trim(item#>>'{payload,content,content_html}')),0)=0 or
       octet_length(item::text)>500000 then raise exception 'Invalid article'; end if;
    perform pg_advisory_xact_lock(hashtextextended(p_project||code,0));
    if exists(select from studio_private.writers w where w.project_id=p_project and w.sku=code
        and w.expires>now() and w.owner_id is distinct from (item->>'owner'))
      or ((item->>'version') is not null and not exists(
        select from studio_private.projects where id=p_project and version=item->>'version')) then
      result := result || jsonb_build_object(code,0);
      continue;
    end if;
    if (item->>'base')::bigint=0 then
      insert into studio_private.products(project_id,sku,revision,payload)
        values(p_project,code,1,item->'payload') on conflict do nothing returning revision into rev;
    else
      update studio_private.products set revision=revision+1,payload=item->'payload',updated_at=now()
        where project_id=p_project and sku=code and revision=(item->>'base')::bigint
          and payload->>'name'=item#>>'{payload,name}'
        returning revision into rev;
    end if;
    result := result || jsonb_build_object(code,coalesce(rev,0));
  end loop;
  return result;
end $$;
revoke all on function public.catalogue_sync(text,text,text,jsonb) from public, authenticated;
grant execute on function public.catalogue_sync(text,text,text,jsonb) to anon;
commit;

with secret as materialized (
  select replace(gen_random_uuid()::text || gen_random_uuid()::text,'-','') as token
), created as (
  insert into studio_private.projects(id,key_hash)
  select '',sha256(convert_to(token,'UTF8')) from secret on conflict do nothing returning id
)
select token as sync_code from secret,created;
