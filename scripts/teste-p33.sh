#!/bin/sh
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export DB_PATH="$work/teste.db" CONFIG="$work/config.yaml"
export TELEGRAM_TOKEN='' TELEGRAM_CHAT_ID='' TELEGRAM_RADAR_CHAT_ID=''
python - <<'PY'
from pathlib import Path
import os, sqlite3, yaml
from unittest.mock import patch
from garimpo.__main__ import HEADERS, load_config, main
from garimpo.radar_auto import Radar

produto = dict(nome="RTX 5060 Ti 16 GB", gpu="RTX 5060 Ti", vram_gb=16,
               buscas={"kabum": ["rtx 5060 ti"]}, incluir=["RTX"], excluir=["notebook", "kit"],
               alvo_avista=5500, teto_avista=5600, teto_parcelado=9000,
               radar=dict(ativo=True, fontes=["zoom", "promobit", "hardwarebarato"], herdar_limites=True))
config = dict(radar=dict(ativo=True, avisar_primeira_rodada=True), produtos={"gpu": produto})
Path(os.environ["CONFIG"]).write_text(yaml.safe_dump(config))
geral, produtos = load_config(os.environ["CONFIG"])
radar = Radar(geral["radar"], os.environ["DB_PATH"], HEADERS)
with patch('requests.Session.post', side_effect=AssertionError('envio real proibido')):
    radar.rodada(simular=True)
main(['garimpo','radar','saude'])
with sqlite3.connect(os.environ['DB_PATH']) as db:
    assert not db.execute("SELECT 1 FROM sqlite_master WHERE name='observacoes'").fetchone()
    rows = db.execute("SELECT loja, centavos FROM radar_ofertas ORDER BY centavos").fetchall()
    for loja, valor in rows:
        print(loja, valor / 100, 'alvo' if valor <= 550000 else 'teto' if valor <= 560000 else 'fora do teto')
    n = db.execute('SELECT COUNT(*) FROM radar_pendentes').fetchone()[0]
    assert n == sum(v <= 560000 for _, v in rows)
    assert not db.execute('SELECT 1 FROM radar_eventos WHERE notificado_em IS NOT NULL').fetchone()
    print('Registros:',len(rows),'| elegíveis:', n, '| envios reais: 0')
    if not rows:
        raise SystemExit('Amostra sem resultados; validação inconclusiva.')
PY
