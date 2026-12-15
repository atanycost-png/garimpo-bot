"""Uma busca real por produto; repete o mesmo HTML offline para validar a pausa."""
import os
import tempfile
from unittest.mock import patch

from garimpo.__main__ import Garimpo
from garimpo.stores import get_store
from garimpo.telegram import Telegram

for chave in ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT_ID', 'TELEGRAM_RADAR_CHAT_ID'):
    os.environ[chave] = ''

with tempfile.TemporaryDirectory() as tmp, patch.object(Telegram, 'send') as tg, \
        patch('requests.Session.post', side_effect=AssertionError('POST bloqueado')):
    g = Garimpo(os.environ['CONFIG'], tmp + '/teste.db')
    g.geral['amazon_detalhes'] = True
    print('Busca (min):', g.geral.get('intervalo_minutos'), '| detalhes: 15 min')
    loja = get_store('amazon')
    for p in g.produtos:
        p.buscas = {'amazon': p.buscas['amazon']}
        p.codigos = {}
        respostas = []
        original = g.session.get

        def observar(url, **kwargs):
            r = original(url, **kwargs)
            if '/dp/' not in url:
                respostas.append(r)
            return r

        print(p.key)
        with patch.object(g.session, 'get', side_effect=observar), \
                patch.object(loja, 'fetch_product', wraps=loja.fetch_product) as detalhe:
            itens = g.coletar(p)
            print('aprovados:', len(itens), 'consultas individuais:', detalhe.call_count)
            assert detalhe.call_count <= 1
            if not detalhe.called:
                continue
            codigo = detalhe.call_args.args[1]
            o = next((x for x in itens if x.code == codigo), None)
            if o:
                print(codigo, o.seller, 'preço:', o.price_avista,
                      'cartão:', 'não confirmado' if o.so_pix else o.price_parcelado)
            else:
                print(codigo, 'retirado após verificar a página individual')
        with patch.object(g.session, 'get', side_effect=respostas), \
                patch.object(loja, 'fetch_product') as repetido:
            segunda = g.coletar(p)
            repetido.assert_not_called()
            assert all(x.so_pix for x in segunda)
            print('Repetição offline: sem nova consulta individual e sem reutilizar preço de cartão')
    tg.assert_not_called()
    g.print_saude()
    g.db.conn.close()
    g.session.close()
