#!/bin/bash
# Copia el bot al server, instala lo que pide y lo (re)inicia. Usa piezas de ~/jinx-dj/server.py (jinx/dj).
# El token va en server:~/jinx-dj-discord/.env (DISCORD_TOKEN=..., modo 600), fuera del repo.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
host=${1:-server}

ssh "$host" 'mkdir -p ~/jinx-dj-discord ~/.config/systemd/user && test -f ~/jinx-dj-discord/.env && test -f ~/jinx-dj/server.py'
scp -q "$here"/{bot,sala,cerebro,reglas,mezcla,youtube}.py "$here"/test_*.py "$here/requirements.txt" "$host:jinx-dj-discord/"
scp -q "$here/jinx-dj-discord.service" "$host:.config/systemd/user/"
ssh "$host" 'set -e
cd ~/jinx-dj-discord
test -d venv || python3 -m venv venv
./venv/bin/pip install -q -r requirements.txt
PYTHONDONTWRITEBYTECODE=1 ./venv/bin/python -m unittest -q test_reglas test_mezcla test_cerebro test_sala test_youtube >/tmp/jinx-dj-discord-pruebas 2>&1 || { cat /tmp/jinx-dj-discord-pruebas; exit 1; }
tail -3 /tmp/jinx-dj-discord-pruebas
systemctl --user stop jinx-dj-discord-prueba 2>/dev/null || true
systemctl --user daemon-reload
systemctl --user enable -q jinx-dj-discord
systemctl --user restart jinx-dj-discord
sleep 12
systemctl --user is-active jinx-dj-discord
journalctl --user -u jinx-dj-discord --no-pager -n 6 | cut -c1-200'
