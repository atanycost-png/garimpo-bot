"""Ensaio P3.5: execute por stdin na imagem de teste, sem volumes de produção."""
import os
import tempfile
from unittest.mock import patch

from garimpo.__main__ import Garimpo, HEADERS
from garimpo import descoberta
from garimpo.telegram import Telegram

for key in ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT_ID', 'TELEGRAM_RADAR_CHAT_ID'):
    os.environ[key] = ''

with tempfile.TemporaryDirectory() as pasta, patch.object(Telegram, 'send', return_value=False) as tg, \
        patch('requests.Session.post', side_effect=AssertionError('POST bloqueado')):
    g = Garimpo(os.environ['CONFIG'], pasta + '/p35.db')
    for produto in g.produtos:
        if 'amazon' not in produto.buscas:
            continue
        produto.buscas = {'amazon': produto.buscas['amazon']}
        produto.codigos = {}
        ofertas = g.coletar(produto)
        print(produto.key, 'Amazon:', len(ofertas), 'aprovadas; completa:', 'amazon' in g.lojas_ok)
    g.print_saude()
    for cpu in ('ryzen-7-5700x3d', 'core-i5-12400f'):
        try:
            itens = descoberta.hardwarebarato('processadores/' + cpu, HEADERS)
            print('Hardware Barato', cpu, len(itens), 'candidatos')
        except Exception as exc:
            print('Hardware Barato', cpu, 'FALHA:', type(exc).__name__)
    for loja in descoberta.PROMOBIT:
        try:
            hits = descoberta._pagina_promobit(loja, HEADERS)
            print('Promobit', loja, 'itens brutos:', len(hits))
        except Exception as exc:
            status = getattr(getattr(exc, 'response', None), 'status_code', None)
            print('Promobit', loja, 'FALHA:', status or type(exc).__name__)
    print('Fim do diagnóstico. Telegram bloqueado; chamadas simuladas:', tg.call_count)
    g.session.close()
    g.db.conn.close()
