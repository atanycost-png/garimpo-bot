"""Diagnóstico público P3.6.2: não lê configuração, SQLite ou credenciais do bot."""
import time

import requests
from bs4 import BeautifulSoup

from garimpo.__main__ import HEADERS
from garimpo.stores import get_store
from garimpo.stores.catalogo import ErroCatalogo


with requests.Session() as s:
    s.headers.update(HEADERS)
    for nome, asin in [('RTX', 'B0GP86P4MR'), ('Ryzen', 'B0HPQDWN8D'), ('Cooler', 'B0H7798SCP')]:
        try:
            ofertas = get_store('amazon').fetch_product(s, asin)
            if not ofertas:
                print(nome, asin, 'indisponível')
            for o in ofertas:
                print(nome, asin, 'vendedor:', o.seller, 'oficial:', o.official, 'à vista:', o.price_avista,
                      'total cartão:', 'não confirmado' if o.so_pix else o.price_parcelado)
        except ErroCatalogo as exc:
            print(nome, asin, str(exc))
        except requests.RequestException as exc:
            print(nome, asin, getattr(exc.response, 'status_code', None) or type(exc).__name__)
        time.sleep(2)

    # Sondagem apenas: nenhuma loja experimental é cadastrada.
    for nome, url, seletor in [
        ('Gigantec', 'https://www.gigantec.com.br/catalogsearch/result/?q=ssd', '.product-item, .products-grid > li.item'),
        ('Terabyte', 'https://www.terabyteshop.com.br/busca?str=ssd', '.pbox,.proditem'),
        ('Magalu', 'https://www.magazineluiza.com.br/busca/ssd/', '[data-testid="product-card-container"]'),
        ('Mercado Livre', 'https://lista.mercadolivre.com.br/ssd', '.ui-search-layout__item'),
        ('Pichau', 'https://www.pichau.com.br/search?q=ssd', '#__NEXT_DATA__'),
    ]:
        try:
            r = s.get(url, timeout=20, allow_redirects=False)
            if 'account-verification' in r.headers.get('Location', ''):
                print(nome, r.status_code, 'verificação de conta')
            elif r.status_code != 200:
                print(nome, 'HTTP', r.status_code)
            else:
                b = BeautifulSoup(r.content, 'html.parser')
                print(nome, 'HTTP 200, elementos esperados:', len(b.select(seletor)))
        except requests.RequestException as exc:
            print(nome, type(exc).__name__)
