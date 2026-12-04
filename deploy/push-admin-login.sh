#!/usr/bin/env bash
# Sends the /admin login from .env.admin (repository root, git-ignored) to the server's
# deploy/.env without printing it: the values only travel through SSH's stdin.
#
#   deploy/push-admin-login.sh [path/to/.env.admin]
#
# Replaces ADMIN_USER and ADMIN_PASSWORD, creates ADMIN_SESSION_SECRET if missing, keeps a
# backup at deploy/.env.bak-admin (mode 600). Takes effect on the next
# `docker compose -f deploy/docker-compose.prod.yml up -d` on the server.
# shellcheck disable=SC2016,SC2029  # the $vars in the remote script are meant for the server
set -euo pipefail

HOST="${DEPLOY_HOST:?set DEPLOY_HOST, e.g. export DEPLOY_HOST=root@<vps-ip>}"
REMOTE_DIR="${REMOTE_DIR:-/opt/rag-acelera}"
FILE="${1:-$(git rev-parse --show-toplevel)/.env.admin}"

fail() { echo "error: $*" >&2; exit 1; }

[ -f "$FILE" ] || fail "$FILE not found"
user=$(sed -n 's/^ADMIN_USER=//p' "$FILE" | tail -n 1 | tr -d '\r')
password=$(sed -n 's/^ADMIN_PASSWORD=//p' "$FILE" | tail -n 1 | tr -d '\r')
[ -n "$user" ] || fail "ADMIN_USER is empty in $FILE"
[ "${#password}" -ge 12 ] || fail "ADMIN_PASSWORD needs at least 12 characters"
# Values are written single-quoted, which docker compose reads literally ($, spaces and double
# quotes are fine); only a single quote would end the value early.
case "$user$password" in
  *"'"*) fail "no single quote (') in the user or password" ;;
esac

# Runs on the server. Reads the two new lines from stdin; prints only counts and paths.
remote='
set -euo pipefail
env_file="$1/deploy/.env"
[ -f "$env_file" ] || { echo "error: $env_file not found on the server" >&2; exit 1; }
umask 077
new=$(mktemp)
grep -v -E "^(ADMIN_USER|ADMIN_PASSWORD)=" "$env_file" > "$new" || true
cat >> "$new"
if ! grep -q "^ADMIN_SESSION_SECRET=." "$new"; then
  grep -v "^ADMIN_SESSION_SECRET=" "$new" > "$new.2" || true
  echo "ADMIN_SESSION_SECRET=$(openssl rand -hex 32)" >> "$new.2"
  mv "$new.2" "$new"
fi
cp -p "$env_file" "$env_file.bak-admin"
chmod 600 "$new"
mv "$new" "$env_file"
for key in ADMIN_USER ADMIN_PASSWORD ADMIN_SESSION_SECRET; do
  echo "$key: $(grep -c "^$key=." "$env_file") line(s) set"
done
ls -l "$env_file" | cut -d" " -f1
'

printf "ADMIN_USER='%s'\nADMIN_PASSWORD='%s'\n" "$user" "$password" \
  | ssh "$HOST" "bash -c $(printf %q "$remote") _ $(printf %q "$REMOTE_DIR")"
echo "done: $HOST:$REMOTE_DIR/deploy/.env (applies on the next up -d)"
