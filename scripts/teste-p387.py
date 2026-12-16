"""Radar isolado: duas fontes opcionais, sem Telegram, com repetição offline."""
import json
import os
import tempfile
from pathlib import Path
from unittest.mock import patch

import yaml
from garimpo import descoberta, regras_radar
from garimpo.__main__ import Garimpo, load_config
from garimpo.telegram import Telegram

for var in ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT_ID', 'TELEGRAM_RADAR_CHAT_ID'):
    os.environ[var] = ''
origem = os.environ['CONFIG']
_, anteriores = load_config(origem)
dados = yaml.safe_load(Path(origem).read_text())
dados['radar'].update(ativo=True, avisar_primeira_rodada=False, buscas=[])
for produto in dados['produtos'].values():
    produto['radar']['fontes'] = ['setupbarato', 'promotech']

with tempfile.TemporaryDirectory() as pasta, patch.object(Telegram, 'send', return_value=True) as tg, \
        patch('requests.Session.post', side_effect=AssertionError('POST bloqueado')) as post:
    cfg = Path(pasta) / 'comparadores.yaml'
    cfg.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False))
    g = Garimpo(str(cfg), str(cfg.with_suffix('.db')))
    assert [(p.key, p.manual_limits) for p in anteriores] == [(p.key, p.manual_limits) for p in g.produtos]
    db = g.db.conn
    grupos = regras_radar.consultas(g.radar.buscas)
    assert grupos and all(k[0] in ('Promotech','SetupBarato') for k in grupos)
    print('Consultas previstas:', len(grupos))
    original = descoberta.consultar
    cache = {}

    def consulta(fonte, loja, termo, headers, filtro, **kwargs):
        chave = fonte, loja, termo, filtro.gpu, filtro.vram_gb
        if chave not in cache:
            try:
                cache[chave] = original(fonte, loja, termo, headers, filtro, **kwargs)
            except Exception as exc:
                cache[chave] = exc
        if isinstance(cache[chave], Exception):
            raise cache[chave]
        return cache[chave]

    with patch.object(descoberta, 'consultar', side_effect=consulta):
        g.radar.rodada()
        tg.assert_not_called()
        for chave, estado, qtd in db.execute('SELECT consulta, estado, quantidade FROM radar_saude'):
            fonte, _, termo, *_ = json.loads(chave)
            print(fonte, termo, estado, qtd)
        print('Consultas realizadas:', len(cache))
        for linha in db.execute('SELECT fonte,COUNT(*),COUNT(DISTINCT loja) FROM radar_ofertas GROUP BY fonte'):
            print('Fonte, candidatos e lojas:', *linha)
        for linha in db.execute('SELECT fonte,loja,titulo,centavos FROM radar_ofertas ORDER BY centavos'):
            print(linha[0], linha[1], linha[2][:85], f'R$ {linha[3]/100:.2f}')
        def contagens():
            return tuple(db.execute('SELECT COUNT(*) FROM '+t).fetchone()[0]
                         for t in ('radar_ofertas','radar_eventos','observacoes'))
        antes = contagens()
        with patch('requests.Session.request', side_effect=AssertionError('replay offline')) as rede:
            g.radar.rodada()
            rede.assert_not_called()
        assert antes == contagens() and antes[2] == 0
        tg.assert_not_called()
        post.assert_not_called()
        assert db.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        print('Candidatos, eventos, observações diretas:', antes)
        print('Repetição offline sem novos eventos | SQLite OK | envios reais: 0')
    db.close()
    g.session.close()
