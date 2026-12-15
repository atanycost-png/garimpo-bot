"""Ensaio consolidado, sem alteração do YAML original ou do banco real."""
import resource
from collections import deque
from contextlib import ExitStack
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
dados['geral']['lojas_simultaneas'] = 3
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
    # Uma fila por loja e método: nunca há dois produtores para a mesma fila.
    filas = {}
    def adaptar(fn, fila, offline):
        def chamada(sessao, termo, **kwargs):
            if offline:
                esperado, resultado, erro = fila.popleft()
                assert esperado == (termo, kwargs)
                if erro is not None:
                    raise erro
                return resultado
            try:
                resultado = fn(sessao, termo, **kwargs)
            except Exception as exc:
                fila.append(((termo, kwargs), None, exc))
                raise
            fila.append(((termo, kwargs), resultado, None))
            return resultado
        return chamada

    def executar(bot, offline):
        tg.reset_mock()
        with ExitStack() as stack:
            if offline:
                stack.enter_context(patch('time.sleep'))
                rede = stack.enter_context(patch('requests.Session.request', side_effect=AssertionError('offline')))
            for nome in sorted({k for p in bot.produtos for k in (*p.buscas, *p.codigos)}):
                loja = get_store(nome)
                for metodo in ('fetch', 'fetch_product'):
                    if hasattr(loja, metodo):
                        fila = filas.setdefault((nome, metodo), deque())
                        stack.enter_context(patch.object(loja, metodo, adaptar(getattr(loja, metodo), fila, offline)))
            bot.rodada()
            if offline:
                rede.assert_not_called()
        con = bot.db.conn
        assert con.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
        linhas = con.execute('SELECT produto, loja, codigo, preco_avista, preco_parcelado, so_pix FROM observacoes ORDER BY 1,2,3').fetchall()
        return [tuple(linha) for linha in linhas], list(tg.call_args_list)

    inicio, cpu = time.monotonic(), time.process_time()
    real = executar(g, False)
    print('Rodada paralela (s):', round(time.monotonic()-inicio, 2), 'CPU (s):', round(time.process_time()-cpu, 2),
          'Pico RSS (MiB):', round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024, 1))
    print('Observações:', len(real[0]), 'alertas simulados:', len(real[1]))
    for (nome, metodo), fila in filas.items():
        for (termo, _), _, erro in fila:
            if erro is not None:
                print('Exceção:', nome, metodo, termo, type(erro).__name__)
    for row in db.execute('SELECT produto, COUNT(*), MIN(preco_avista), MIN(CASE WHEN so_pix=0 THEN preco_parcelado END) FROM observacoes GROUP BY produto'):
        print(*row)
    dados['geral']['lojas_simultaneas'] = 1
    cfg.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False))
    outro = Garimpo(str(cfg), str(cfg.with_suffix('.offline.db')))
    replay = executar(outro, True)
    assert not any(filas.values()), 'Consultas não reproduzidas'
    assert real[0] == replay[0], 'Divergência de ofertas ou preços'
    assert real[1] == replay[1], 'Divergência de mensagens'
    post.assert_not_called()
    print('Replay sequencial offline: ofertas, preços e mensagens iguais | SQLite OK | envios reais: 0')
    for bot in (g, outro):
        bot.session.close()
        bot.db.conn.close()
