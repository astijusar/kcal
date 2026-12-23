#!/usr/bin/env bash
# Builds the image and tests it the way people run it: from a folder with only docker-compose.yml
# and .env, with its hardening, on a new volume. Checks the password setting, the health check, a
# food search, backup, restore, the README's override file, and a data folder that isn't writable.
# Removes everything it made.
#   tests/image_test.sh [port]
set -euo pipefail
unset KCAL_PASSWORD ANTHROPIC_API_KEY LOCAL_VISION_URL VISION_MODEL OFF_LANG ALLOW_HOSTS ALLOW_NETS  # they'd win over .env
cd "$(dirname "$0")/.."
port=${1:-8490} name=kcal-image-test
version=$(sed -n 's/^VERSION = "\(.*\)"$/\1/p' app/server.py)
url=http://127.0.0.1:$port
tmp=$(mktemp -d)
cp docker-compose.yml "$tmp"
cat > "$tmp/test.yml" <<EOF
services:
  kcal:
    image: $name
    pull_policy: never
    ports: !override ["127.0.0.1:$port:8091"]
EOF
compose() { docker compose -p "$name" -f "$tmp/docker-compose.yml" -f "$tmp/test.yml" "$@"; }
finish() {
  code=$?
  [ -f "$tmp/.env" ] || echo "KCAL_PASSWORD=" > "$tmp/.env"  # or compose won't clean up
  if [ $code != 0 ]; then echo "FAILED"; compose logs --no-color || true; fi
  compose down -v --remove-orphans >/dev/null 2>&1 || true
  docker image rm "$name" >/dev/null 2>&1 || true
  rm -rf "$tmp"
  exit $code
}
trap finish EXIT
ok() { echo "ok  $1"; }
same() { if [ "$1" = "$2" ]; then ok "$3"; else echo "$3: expected '$2', got '$1'"; return 1; fi; }
curl() { command curl -sS -b "$tmp/cookies" -c "$tmp/cookies" "$@"; }
sign_in() {  # -> the status; the password is in JSON
  curl -o /dev/null -w '%{http_code}' -H 'Content-Type: application/json' "$url/api/login" -d "{\"password\":$1}"
}
day() { curl -f "$url/api/day/2026-11-11"; }
add() {
  curl -f -o /dev/null -H 'Content-Type: application/json' "$url/api/entries" \
    -d "{\"day\":\"2026-11-11\",\"name\":\"$1\",\"kcal\":$2}"
}

docker build -q -t "$name" --build-arg VERSION="$version" . >/dev/null
same "$(docker image inspect -f '{{index .Config.Labels "org.opencontainers.image.version"}}' "$name")" \
  "$version" "version label"

if said=$(compose up -d 2>&1); then echo "started without KCAL_PASSWORD"; exit 1; fi
grep -q "KCAL_PASSWORD='your password' to a file named .env" <<< "$said"; ok "no start without a choice about the password"
echo "KCAL_PASSWORD=" > "$tmp/.env"
compose up -d --wait --wait-timeout 90 2>/dev/null
ok "healthy on a new volume"
grep -q '"login":false' <<< "$(curl -f "$url/api/config")"; ok "an empty password means no login"
# every character that Compose treats specially, written the way .env.example says
echo "KCAL_PASSWORD='a\$b \$HOME \"c\" #d \\ it\'s'" > "$tmp/.env"
compose up -d --wait --wait-timeout 90 2>/dev/null
same "$(sign_in '"a"')" 401 "a wrong password"
password='"a$b $HOME \"c\" #d \\ it'"'"'s"'
same "$(sign_in "$password")" 200 "a password with special characters"
same "$(curl -f "$url/healthz")" ok "/healthz"
grep -q '"Bananas, raw"' <<< "$(curl -f "$url/api/foods?q=banana")"; ok "food search"
grep -qi '<!doctype html>' <<< "$(curl -f "$url/")"; ok "page"
same "$(compose exec -T kcal id -u)" 1000 "not root"
same "$(compose exec -T kcal head -n 1 LICENSE)" "MIT License" "the licence is in the image"
if compose exec -T kcal touch /app/x 2>/dev/null; then echo "/app is writable"; exit 1; fi; ok "read-only"
same "$(compose exec -T kcal sed -n 's/^\(CapEff\|NoNewPrivs\):\t//p' /proc/1/status | tr '\n' ' ')" \
  "0000000000000000 1 " "no capabilities, no new privileges"
same "$(docker inspect -f '{{json .HostConfig.LogConfig}}' "$(compose ps -q kcal)")" \
  '{"Type":"json-file","Config":{"max-file":"3","max-size":"10m"}}' "a limited log"

same "$(docker inspect -f '{{.HostConfig.Memory}} {{.HostConfig.PidsLimit}}' "$(compose ps -q kcal)")" \
  "536870912 256" "limits for memory and processes"

add Skyr 120; add Toast 80
before=$(day)
compose exec -T kcal python backup.py save > "$tmp/kcal.db" 2>/dev/null
add Mistake 999
compose exec -T kcal python backup.py restore < "$tmp/kcal.db" 2>/dev/null
same "$(day)" "$before" "backup and restore while it runs"
compose down -v 2>/dev/null
compose run --rm -T kcal python backup.py restore < "$tmp/kcal.db" 2>/dev/null
compose up -d --wait --wait-timeout 90 2>/dev/null
sign_in "$password" >/dev/null  # a new server: the old sign-in doesn't count there
same "$(day)" "$before" "restore on a new volume"
compose up -d --wait --force-recreate 2>/dev/null
same "$(day)" "$before" "the log survives a new container"

# The README's docker-compose.override.yml for a model of your own, as Compose reads it.
mkdir "$tmp/own-model"
cp docker-compose.yml "$tmp/.env" "$tmp/own-model"
sed -n '/^   ```yaml$/,/^   ```$/{/```/d;s/^   //p;}' README.md > "$tmp/own-model/docker-compose.override.yml"
config=$(cd "$tmp/own-model" && docker compose config --format json | tr -d ' \n')
grep -q '"LOCAL_VISION_URL":"http://ollama:11434"' <<< "$config"; ok "the README's override sets the model's address"
grep -q '"depends_on":{"kcal":' <<< "$config"; ok "kcal starts before the model, so it runs without it"

# A folder that belongs to someone else, as when Docker makes it.
mkdir -m 0555 "$tmp/data"
if said=$(docker run --rm -u 12345:12345 -v "$tmp/data:/data" "$name" 2>&1); then exit 1; fi
same "$(wc -l <<< "$said")" 1 "one line when the data folder isn't writable"
grep -q 'sudo chown -R 12345:12345' <<< "$said"; ok "which says what to do"
