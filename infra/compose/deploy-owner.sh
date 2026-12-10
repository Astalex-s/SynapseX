#!/usr/bin/env bash
set -euo pipefail
umask 077

# SSH invokes this script via a forced command for the dedicated deployment account.
# Use a fixed server-owned configuration and accept only a revision and image stream.
request=${1:-}
if [[ $request == probe ]]; then
    printf 'SynapseX release command ready\n'
    exit 0
fi
if [[ ! $request =~ ^release\ ([a-f0-9]{40})$ ]]; then
    printf 'Invalid release command\n' >&2
    exit 2
fi
revision=${BASH_REMATCH[1]}

config=/etc/synapsex/actions
backup_dir=/var/backups/synapsex
project=synapsex-owner
db=$project-db-1
api_image=$project-api:$revision
web_image=$project-web:$revision
compose=(docker compose --env-file "$config/identity.env" --project-name "$project"
    -f "$config/compose.yaml" -f "$config/compose.identity.yaml"
    -f "$config/compose.vault.yaml" -f "$config/compose.restart.yaml"
    -f "$config/compose.scanner.yaml")

exec 9>/run/lock/synapsex-owner-deploy.lock
flock -n 9
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT

container_image() {
    docker inspect --format '{{.Config.Image}}' "$project-$1-1"
}

write_override() {
    cat > "$1" <<EOF
services:
  api:
    image: $2
  web:
    image: $3
  migrate:
    image: $2
  reminders:
    image: $4
EOF
}

activate() {
    "${compose[@]}" -f "$1" up --detach --no-deps --no-build --pull never --wait --wait-timeout 120 api web reminders &&
    # Recreate the proxy so it resolves the new container addresses.
    "${compose[@]}" -f "$1" up --detach --no-deps --no-build --pull never --force-recreate \
        --wait --wait-timeout 120 nginx
}

smoke() {
    local url
    for url in http://127.0.0.1:8088 https://synapsex.autonode.ru; do
        curl --fail --silent --show-error --retry 5 --retry-all-errors --max-time 10 "$url/health" >/dev/null || return
        curl --fail --silent --show-error --retry 5 --retry-all-errors --max-time 10 "$url/api/v1/health" >/dev/null || return
    done
    [[ $(curl --silent --show-error --max-time 10 -o /dev/null -w '%{http_code}' \
        https://synapsex.autonode.ru/api/v1/workspaces) == 401 ]]
}

previous_api=$(container_image api)
previous_web=$(container_image web)
previous_reminders=$(container_image reminders)
write_override "$work/previous.yaml" "$previous_api" "$previous_web" "$previous_reminders"
write_override "$work/release.yaml" "$api_image" "$web_image" "$api_image"
"${compose[@]}" -f "$work/release.yaml" config --quiet

timeout 480 docker load --quiet
for image in "$api_image" "$web_image"; do
    [[ $(docker image inspect --format '{{index .Config.Labels "org.opencontainers.image.revision"}}' \
        "$image") == "$revision" ]]
done

if [[ $previous_api == "$api_image" && $previous_web == "$web_image" && $previous_reminders == "$api_image" ]]; then
    smoke
    printf 'Revision %s is already deployed\n' "$revision"
    exit 0
fi

backup="$backup_dir/pre-$revision-$(date -u +%Y%m%dT%H%M%SZ).dump.enc"
pass_file="$config/backup.pass"
docker exec "$db" pg_dump -U postgres -d synapsex -Fc |
    openssl enc -aes-256-cbc -pbkdf2 -salt -pass "file:$pass_file" -out "$work/backup.enc"
openssl enc -d -aes-256-cbc -pbkdf2 -pass "file:$pass_file" -in "$work/backup.enc" |
    docker exec -i "$db" pg_restore --list > /dev/null
install -m 0600 "$work/backup.enc" "$backup"
printf 'Verified encrypted backup: %s\n' "$backup"

"${compose[@]}" -f "$work/release.yaml" run --rm -T --no-deps --pull never migrate
if ! activate "$work/release.yaml" || ! smoke; then
    printf 'Release failed smoke checks. Restoring previous images, keeping the upgraded database.\n' >&2
    activate "$work/previous.yaml" && smoke || printf 'Previous images require manual recovery.\n' >&2
    exit 1
fi

install -m 0600 "$work/previous.yaml" "$config/previous.yaml"
install -m 0600 "$work/release.yaml" "$config/release.yaml"
printf 'Deployed %s\n' "$revision"
docker exec "$db" psql -U postgres -d synapsex -Atc 'SELECT version_num FROM alembic_version'
