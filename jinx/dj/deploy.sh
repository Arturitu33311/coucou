#!/bin/bash
# Copies the DJ to the server and (re)starts it. It listens on 127.0.0.1 only; publishing it on the tailnet is a
# separate, deliberate step (see README.md).
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
host=${1:-server}

ssh "$host" 'mkdir -p ~/jinx-dj ~/.config/systemd/user'
scp -q "$here/server.py" "$host:jinx-dj/server.py"
scp -q "$here/jinx-dj.service" "$host:.config/systemd/user/jinx-dj.service"
ssh "$host" 'set -e
v=~/.hermes/hermes-agent/venv/bin/hermes-secrets
# the token is made on the server and never printed
"$v" get JINX_DJ_TOKEN >/dev/null 2>&1 && [ -n "$("$v" get JINX_DJ_TOKEN 2>/dev/null)" ] ||
  "$v" add "JINX_DJ_TOKEN=$(python3 -c "import secrets; print(secrets.token_urlsafe(32))")" >/dev/null
systemctl --user daemon-reload
systemctl --user enable -q jinx-dj
systemctl --user restart jinx-dj
sleep 2
systemctl --user is-active jinx-dj'
