"""Uma leitura da página da Amazon, sem carrinho, banco de produção ou Telegram."""
import os
from unittest.mock import patch

from garimpo.__main__ import Garimpo, get_store, level

for chave in ('TELEGRAM_TOKEN', 'TELEGRAM_CHAT_ID', 'TELEGRAM_RADAR_CHAT_ID'):
    os.environ[chave] = ''
g = Garimpo(os.environ['CONFIG'], ':memory:')
p = next(p for p in g.produtos if p.key == 'ryzen-7-5700x3d')
try:
    with patch('requests.Session.post', side_effect=AssertionError('POST desativado')), \
            patch.object(g.tg, 'send', side_effect=AssertionError('Telegram desativado')):
        itens = get_store('amazon').fetch_product(g.session, 'B0HPQDWN8D')
        if not itens:
            print('Anúncio indisponível')
        for o in itens:
            print(o.code, o.name, '| vendedor:', o.seller)
            print('À vista:', o.price_avista, '| cartão:', None if o.so_pix else o.price_parcelado)
            print('Prazo:', o.envio_estimado, '| indicação de importação:', o.importacao)
            print('Passou nos filtros:', p.matches(o), '| nível pelos limites manuais:', level(o, p.manual_limits))
            print('Avisos na prévia local:')
            for linha in g._mensagem(p, o, 'alvo', False, p.manual_limits).splitlines():
                if linha.startswith(('🟡', '🌎')):
                    print(linha)
        print('Envios reais: 0')
finally:
    g.session.close()
    g.db.conn.close()
