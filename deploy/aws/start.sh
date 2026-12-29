#!/bin/bash
# Runs on every boot: fetch secrets, build the image, start Holler.
# Changed your repos or keys? Update the stack, then reboot the server.
set -euo pipefail

ENV_FILE=${ENV_FILE:-/run/holler.env}
SOURCE=$(cd "$(dirname "$0")/../.." && pwd)

secret() {
  aws secretsmanager get-secret-value --region "$AWS_REGION" \
    --secret-id "$1" --query SecretString --output text
}

token=$(secret "$TOKEN_SECRET")
settings=$(secret "$SETTINGS_SECRET")

umask 077
{
  echo "HOLLER_TOKEN=$token"
  echo "NTFY_TOPIC=$NTFY_TOPIC"
  python3 -c 'import json, sys
for key, value in json.load(sys.stdin).items():
    print(f"{key}={value}")' <<<"$settings"
} >"$ENV_FILE"

docker build -t holler "$SOURCE"
docker rm -f holler 2>/dev/null || true
docker run -d --name holler --restart unless-stopped \
  --env-file "$ENV_FILE" -p 8787:8787 \
  -v "$SOURCE/config:/config:ro" -v holler-repos:/repos -v holler-data:/data \
  --cap-drop ALL --security-opt no-new-privileges:true \
  holler
rm -f "$ENV_FILE"

for _ in $(seq 30); do
  if curl -fs localhost:8787/health; then
    exit 0
  fi
  sleep 2
done
docker logs holler
exit 1
