"""Sondagem de leitura: seletores antigos, sem login, redirecionamento ou gravação."""
import time
from urllib.parse import urlsplit

import requests
from bs4 import BeautifulSoup
from garimpo.__main__ import HEADERS

LOJAS = [
    ('Terabyte', 'www.terabyteshop.com.br/busca?str={}', '.pbox, .proditem'),
    ('Gigantec', 'www.gigantec.com.br/catalogsearch/result/?q={}', '.product-item, .products-grid > li.item'),
    ('Magalu', 'www.magazineluiza.com.br/busca/{}/', '[data-testid="product-card-container"]'),
    ('Mercado Livre', 'lista.mercadolivre.com.br/{}', '.ui-search-layout__item'),
]
for nome, caminho, seletor in LOJAS:
    with requests.Session() as sessao:
        for termo in ('5700x3d', 'ssd'):
            if termo == 'ssd':
                time.sleep(2)
            try:
                resp = sessao.get('https://' + caminho.format(termo), headers=HEADERS,
                                  timeout=20, allow_redirects=False)
                destino = urlsplit(resp.headers.get('Location', ''))
                pagina = BeautifulSoup(resp.content, 'html.parser')
                titulo = pagina.title.get_text(' ', strip=True).casefold() if pagina.title else ''
                barreira = any(x in titulo for x in ('just a moment', 'não é possível acessar',
                                                      'captcha', 'access denied', 'verificação'))
                cards = pagina.select(seletor)
                print(nome, termo, 'HTTP', resp.status_code, 'cards antigos:', len(cards),
                      'sinal de bloqueio:', barreira, 'redirecionamento:',
                      destino.hostname or ('relativo' if destino.path else '-'))
                if barreira or resp.status_code != 200:
                    break
            except (requests.RequestException, ValueError) as erro:
                print(nome, termo, type(erro).__name__)
                break
print('Fim da sondagem. Cards não confirmam estoque ou preço.')
