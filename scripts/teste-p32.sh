#!/bin/sh
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export TELEGRAM_TOKEN='' TELEGRAM_CHAT_ID='' TELEGRAM_RADAR_CHAT_ID=''
export DB_PATH="$work/radar.db" CONFIG="$work/config.yaml"
python -m garimpo cobertura "rtx 5060 ti" mouse ssd memória headset monitor cooler --placa rtx-5060-ti-16gb --placa rtx-5070
python -m garimpo radar hardwarebarato rtx-5060-ti-16gb --gpu "RTX 5060 Ti" --vram 16
python -m garimpo radar listar
python - <<'PY'
import os, yaml, requests
from garimpo.__main__ import HEADERS
from garimpo.stores import get_store
with open(os.environ['CONFIG'], 'w') as f:
    yaml.safe_dump({'produtos': {}, 'radar': {'ativo': False, 'buscas': [
        dict(loja='hardwarebarato', termo='rtx-5060-ti-16gb', gpu='RTX 5060 Ti', vram_gb=16)]}}, f)
with requests.Session() as session:
    session.headers.update(HEADERS)
    for loja, codigo in [('amazon', 'B0DBR3DZWG'), ('waz', 'ssd-120gb-sata3-kingspec-p4-120g-2-5pol-6gb-s-leitura-500mb-s-escrita-350mb-s-p4-120-133505-html')]:
        try:
            ofertas = get_store(loja).fetch_product(session, codigo)
            print(loja, [(o.name, o.price_avista, o.available) for o in ofertas])
        except (requests.RequestException, ValueError) as e:
            print(loja, 'erro:', e)
PY
python -m garimpo radar simular
