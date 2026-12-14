#!/bin/sh
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export DB_PATH="$work/teste.db" CONFIG="$work/config.yaml"
export TELEGRAM_TOKEN='' TELEGRAM_CHAT_ID='' TELEGRAM_RADAR_CHAT_ID=''
python - <<'PY'
from pathlib import Path
from unittest.mock import patch
import os, yaml
from garimpo.__main__ import Garimpo, main

cpu = 'Core i5-12400F'
produto = dict(nome=cpu, cpu=cpu, buscas={'kabum':[cpu]},
               radar=dict(ativo=True, fontes=['hardwarebarato']))
cfg = dict(geral=dict(paginas=1), produtos={'intel':produto},
           radar=dict(ativo=True, historico_dias=90, avisar_primeira_rodada=True))
Path(os.environ['CONFIG']).write_text(yaml.safe_dump(cfg))
with patch('requests.Session.post', side_effect=AssertionError('envio inesperado')):
    g = Garimpo(os.environ['CONFIG'], os.environ['DB_PATH'])
    g.rodada()
    with patch('garimpo.telegram.Telegram.send', return_value=True) as preview:
        g.radar.rodada()
        for chamada in preview.call_args_list:
            print('[SIMULAÇÃO]', chamada.args[0])
        print('Mensagens simuladas:', preview.call_count)
    print('Publicações, eventos, pendências:', [g.db.conn.execute('SELECT COUNT(*) FROM '+t).fetchone()[0]
          for t in ('radar_ofertas','radar_eventos','radar_pendentes')])
    g.print_saude()
    g.db.conn.close()
    g.session.close()
    main(['garimpo', 'resumo', '--simular'])
PY
