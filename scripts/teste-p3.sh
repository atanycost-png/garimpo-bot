#!/bin/sh
# Ambiente descartável: não usa credenciais, configuração nem banco do monitor.
set -eu
work=$(mktemp -d)
export DB_PATH="$work/radar.db" TELEGRAM_TOKEN='' TELEGRAM_CHAT_ID=''
python -m garimpo radar todas "rtx 5060 ti" --gpu "RTX 5060 Ti" --vram 16
python -m garimpo radar magalu "rtx 5060 ti" --gpu "RTX 5060 Ti" --vram 16
python -m garimpo radar listar
python -m garimpo radar historico
python - <<'PY'
import os, sqlite3
with sqlite3.connect(os.environ["DB_PATH"]) as db:
    tables = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    print("Tabelas:", sorted(tables))
    if tables != {"radar_ofertas", "radar_eventos"}:
        raise SystemExit("Tabelas inesperadas no teste isolado")
    print("Publicações e visualizações:", db.execute("SELECT COUNT(*), SUM(vistas) FROM radar_ofertas").fetchone())
    print("Eventos:", db.execute("SELECT tipo, COUNT(*) FROM radar_eventos GROUP BY tipo").fetchall())
PY
