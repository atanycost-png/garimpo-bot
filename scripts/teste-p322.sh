#!/bin/sh
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export DB_PATH="$work/radar.db" TELEGRAM_TOKEN='' TELEGRAM_CHAT_ID='' TELEGRAM_RADAR_CHAT_ID=''
python - <<'PY'
import os
from unittest.mock import patch
from garimpo.radar_auto import Radar
from garimpo.__main__ import HEADERS
buscas = [dict(loja='todas', termo='rtx 5060 ti', gpu='RTX 5060 Ti', vram_gb=16, hardwarebarato=True)]
buscas.extend(dict(loja='hardwarebarato', termo=slug) for slug in [
    'processadores/ryzen-5-5500', 'placas-mae/amd-am4-b450/asrock-b450m-hdv-r40',
    'memorias-ram/ddr4-8gb-3200', 'fontes/gamemax-gp650-650w'])
with patch('requests.Session.post', side_effect=AssertionError('envio inesperado')):
    Radar(dict(ativo=True, buscas=buscas), os.environ['DB_PATH'], HEADERS).rodada()
PY
python -m garimpo radar saude
python -m garimpo radar listar
