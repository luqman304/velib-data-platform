-- Run once, as ACCOUNTADMIN, in a Snowflake worksheet. Everything the pipeline may touch is created here.
-- Replace <PUBLIC_KEY> with the text in .secrets/snowflake_key.pub, without its first and last line.
use role accountadmin;

-- Smallest size, asleep after a minute without queries, and stopped for the month at 20 credits.
create resource monitor if not exists velib_limit with credit_quota = 20 frequency = monthly
  start_timestamp = immediately triggers on 80 percent do notify on 100 percent do suspend;
create warehouse if not exists velib_wh warehouse_size = xsmall auto_suspend = 60 auto_resume = true
  initially_suspended = true resource_monitor = velib_limit;
create database if not exists velib;

create role if not exists velib_pipeline;
grant usage, operate on warehouse velib_wh to role velib_pipeline;
grant usage, create schema on database velib to role velib_pipeline;

-- A service user cannot sign in with a password: only this key opens it.
create user if not exists velib_service type = service default_role = velib_pipeline
  default_warehouse = velib_wh rsa_public_key = '<PUBLIC_KEY>';
grant role velib_pipeline to user velib_service;
grant role velib_pipeline to role sysadmin;

-- The two values the pipeline needs next to the key:
select current_organization_name() || '-' || current_account_name() as snowflake_account,
       'VELIB_SERVICE' as snowflake_user;
