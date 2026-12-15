"""Ensaio consolidado, sem alteração do YAML original ou do banco real."""
import os
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import yaml

from garimpo.__main__ import Garimpo, load_config
from garimpo.regras_radar import consultas
from garimpo.telegram import Telegram

for var in ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT_ID', 'TELEGRAM_RADAR_CHAT_ID'):
    os.environ[var] = ''

original = os.environ['CONFIG']
_, antigos = load_config(original)
dados = yaml.safe_load(Path(original).read_text())
dados['geral']['amazon_detalhes'] = True
for item in dados['produtos'].values():
    for loja in ('hardstore', 'ciapc', 'mainfostore'):
        item['buscas'][loja] = list(item['buscas']['amazon'])
    fontes = item['radar']['fontes']
    if 'boletando' not in fontes:
        fontes.append('boletando')
    if item.get('cpu') and 'hardwarebarato' not in fontes:
        fontes.append('hardwarebarato')

with tempfile.TemporaryDirectory() as pasta, patch.object(Telegram, 'send', return_value=True) as tg, \
        patch('requests.Session.post', side_effect=AssertionError('POST desativado')) as post:
    cfg = Path(pasta) / 'ensaio.yaml'
    cfg.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False))
    g = Garimpo(str(cfg), str(cfg.with_suffix('.db')))
    assert [(p.key, p.manual_limits) for p in antigos] == [(p.key, p.manual_limits) for p in g.produtos]
    db = g.db.conn
    print('Consultas configuradas:', sum(len(p.buscas) for p in g.produtos), 'diretas;', len(consultas(g.radar.buscas)), 'radar')
    inicio = time.monotonic()
    g.rodada()
    print('Rodada direta (s):', round(time.monotonic() - inicio, 1), 'intervalo (s):', g.geral['intervalo_minutos'] * 60)
    def contagem():
        return db.execute('SELECT COUNT(*) FROM observacoes').fetchone()[0]
    antes = contagem()
    for row in db.execute('SELECT produto, loja, COUNT(*), MIN(preco_avista), MIN(CASE WHEN so_pix=0 THEN preco_parcelado END) FROM observacoes GROUP BY produto, loja ORDER BY produto, loja'):
        print('Aprovadas e mínimos (vista/cartão):', *row)
    g.radar.rodada(simular=True)
    assert antes == contagem()
    g.print_saude()
    post.assert_not_called()
    print('Observações:', antes, 'radar:', db.execute('SELECT COUNT(*) FROM radar_ofertas').fetchone()[0],
          'chamadas Telegram simuladas:', tg.call_count, 'envios reais: 0')
    print('Integridade:', db.execute('PRAGMA integrity_check').fetchone()[0])
    g.session.close()
    db.close()
