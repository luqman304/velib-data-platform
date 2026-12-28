#!/usr/bin/env bash
# Create the key pair the pipeline signs in to Snowflake with. The private half never leaves .secrets/.
set -euo pipefail
cd "$(dirname "$0")/.."
umask 077 && mkdir -p .secrets
[ -e .secrets/snowflake_key.p8 ] && { echo "a key already exists in .secrets/"; exit 1; }
openssl genrsa 2048 2>/dev/null | openssl pkcs8 -topk8 -nocrypt -out .secrets/snowflake_key.p8
openssl rsa -in .secrets/snowflake_key.p8 -pubout -out .secrets/snowflake_key.pub 2>/dev/null
echo "Public key, to paste into snowflake/setup.sql:"
grep -v -- '-----' .secrets/snowflake_key.pub | tr -d '\n'; echo
