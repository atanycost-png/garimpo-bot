"""Triagem de títulos da primeira página. Não gera ofertas, histórico ou alertas."""
import os
import re
import time
from urllib.parse import quote, urlsplit

import requests
from bs4 import BeautifulSoup
from garimpo.__main__ import HEADERS, load_config


def titulos(html):
    soup = BeautifulSoup(html, 'html.parser')
    links = {}
    for tag in soup.select('main a[href*="/products/"]'):
        url = urlsplit(str(tag['href']))
        if url.hostname not in (None, 'shopinfo.com.br', 'www.shopinfo.com.br'):
            continue
        if not re.fullmatch(r'/products/[a-zA-Z0-9_-]+/?', url.path):
            continue
        texto = ' '.join(tag.stripped_strings)
        chave = url.path.rstrip('/')
        if texto and (chave not in links or tag.find_parent(['h2', 'h3'])):
            links[chave] = texto
    return list(links.values())


def ibyte(produtos):
    nomes = []
    for produto in produtos:
        for item in produto['items']:
            nome = item.get('nameComplete') or produto.get('productName')
            for seller in item['sellers']:
                co = seller['commertialOffer']
                if (nome and co.get('IsAvailable') is True and (co.get('AvailableQuantity') or 0) > 0
                        and (co.get('Price') or 0) > 0):
                    nomes.append(nome)
                    break
    return nomes


def main():
    _, produtos = load_config(os.environ['CONFIG'])
    for loja in ('ibyte', 'shopinfo'):
        with requests.Session() as s:
            for i, p in enumerate(produtos):
                termo = p.buscas['amazon'][0]
                if i:
                    time.sleep(15 if loja == 'shopinfo' else 3)
                print(loja, p.key, flush=True)
                try:
                    if loja == 'ibyte':
                        url = 'https://www.ibyte.com.br/api/catalog_system/pub/products/search/' + quote(termo, safe='')
                        params = {'_from': '0', '_to': '23'}
                    else:
                        url = 'https://shopinfo.com.br/search'
                        params = {'q': termo, 'type': 'product'}
                    r = s.get(url, params=params, headers=HEADERS, timeout=20, allow_redirects=False)
                    print('HTTP', r.status_code)
                    if r.status_code not in (200, 206):
                        print('Encerrando esta loja sem repetir a requisição.')
                        break
                    if loja == 'ibyte':
                        dados = r.json()
                        if not isinstance(dados, list):
                            raise ValueError
                        nomes = ibyte(dados)
                        print('Produtos brutos:', len(dados), '| SKUs com estoque e preço:', len(nomes))
                    else:
                        nomes = titulos(r.content)
                        print('Links com título (sem confirmar estoque ou preço):', len(nomes))
                        if not nomes:
                            print('Sem títulos reconhecidos; resultado inconclusivo.')
                            break
                    compativeis = [n for n in nomes if p.matches_title(n)]
                    print('Títulos compatíveis:', len(compativeis))
                    for nome in compativeis[:3]:
                        print(' ', ' '.join(nome.split())[:140])
                except (requests.RequestException, ValueError, TypeError, KeyError, AttributeError) as exc:
                    print('Inconclusivo:', type(exc).__name__)
                    break
    print('Fim. Apenas primeira página; nenhuma oferta gravada.')


if __name__ == '__main__':
    main()
