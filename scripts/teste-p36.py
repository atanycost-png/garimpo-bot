"""Diagnóstico P3.6 sem Telegram ou acesso ao banco real."""
import os
import time
from collections import Counter
from unittest.mock import patch

import requests
from garimpo.__main__ import HEADERS, load_config
from garimpo.stores import get_store
from garimpo import descoberta as d
from garimpo.regras_radar import aceita


def motivo(e):
    return getattr(getattr(e, 'response', None), 'status_code', None) or type(e).__name__


_, produtos = load_config(os.environ['CONFIG'])
with requests.Session() as session, patch('requests.Session.post', side_effect=AssertionError('POST desativado')):
    session.headers.update(HEADERS)
    for loja in ('ciapc', 'mainfostore'):
        for p in [*produtos, None]:
            termo = p.buscas['amazon'][0] if p else 'ssd'
            try:
                xs = get_store(loja).fetch(session, termo, max_pages=2)
            except Exception as e:
                print(loja, termo, 'FALHA', motivo(e), 'parciais', len(getattr(e, 'ofertas', [])))
            else:
                filtrados = [x for x in xs if p.matches(x)] if p else xs
                assert all(x.so_pix for x in xs)
                print(loja, termo, 'coletados', len(xs), 'aprovados' if p else 'controle', len(filtrados))
                if filtrados and p:
                    x = min(filtrados, key=lambda x: x.price_avista)
                    print('  ', x.price_avista, x.name[:110])
            time.sleep(2)
    buscas = [(p.buscas['amazon'][0], p) for p in produtos]
    for termo, p in buscas + [('monitor', None), ('smartphone', None)]:
        try:
            xs, fim = d.consultar('Boletando', 'boletando', termo, HEADERS, p or d.Product('x','x',[]))
            if p:
                xs = [x for x in xs if aceita(dict(incluir=p.incluir, excluir=p.excluir, cpu=p.cpu), x.titulo)]
            print('Boletando', termo, 'candidatos', len(xs), dict(Counter(x.loja for x in xs)), 'encerradas explícitas', len(fim))
        except Exception as e:
            print('Boletando', termo, 'FALHA', motivo(e))
        time.sleep(2)
