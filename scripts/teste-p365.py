"""Mede duas rodadas diretas, na mesma sessão e base descartável, sem radar."""
from collections import Counter, defaultdict
from contextlib import ExitStack
from functools import wraps

from garimpo.stores import get_store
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
    intervalo = max(60, float(g.geral['intervalo_minutos']) * 60)
    dormir = time.sleep
    lojas = sorted({loja for p in g.produtos for loja in p.buscas})

    def medir(fn, nome):
        @wraps(fn)
        def chamada(*args, **kwargs):
            t = time.monotonic()
            contagem[nome] += 1
            try:
                return fn(*args, **kwargs)
            except Exception:
                erros[nome] += 1
                raise
            finally:
                tempos[nome] += time.monotonic() - t
        return chamada

    def pausa(segundos):
        t = time.monotonic()
        dormir(segundos)
        tempos['pausas'] += time.monotonic() - t

    with ExitStack() as pilha:
        for nome in lojas:
            loja = get_store(nome)
            pilha.enter_context(patch.object(loja, 'fetch', medir(loja.fetch, nome)))
        amazon = get_store('amazon')
        pilha.enter_context(patch.object(amazon, 'fetch_product', medir(amazon.fetch_product, 'detalhes')))
        pilha.enter_context(patch('time.sleep', pausa))
        for rodada in (1, 2):
            tempos: dict[str, float] = defaultdict(float)
            contagem, erros = Counter(), Counter()
            antes = db.execute('SELECT COUNT(*) FROM observacoes').fetchone()[0]
            print('Iniciando rodada', rodada, flush=True)
            inicio = time.monotonic()
            g.rodada()
            duracao = time.monotonic() - inicio
            depois = db.execute('SELECT COUNT(*) FROM observacoes').fetchone()[0]
            print(f'Rodada {rodada}: {duracao:.1f}s | margem nominal {intervalo-duracao:.1f}s | '
                  f'observações {depois-antes} | detalhes Amazon {contagem["detalhes"]}')
            print(f'Pausas acumuladas (inclui paginação): {tempos["pausas"]:.1f}s; '
                  'não somar aos tempos dos coletores.')
            for nome, valor in sorted(tempos.items(), key=lambda x: -x[1]):
                if nome != 'pausas':
                    print(f'{nome}: {valor:.1f}s | chamadas={contagem[nome]} | exceções={erros[nome]}')
            if rodada == 1:
                dormir(max(15, intervalo - duracao))
    post.assert_not_called()
    print('Integridade:', db.execute('PRAGMA integrity_check').fetchone()[0], '| envios reais: 0')
    g.session.close()
    db.close()
