'''Ensaio descartável: quarto produto e diagnóstico dos ASINs da RTX.'''
import re
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup
from garimpo.__main__ import HEADERS, get_store
from scripts import teste_p389

TERMO = 'ar condicionado janela 10000 btus'
CHAVE = 'ar-janela-10000'


def cadastro():
    return dict(nome='Ar-condicionado de janela 10.000 BTUs', auto=False,
                buscas={loja: [TERMO] for loja in ('amazon', 'kabum')},
                incluir=[r'\bar[ -]*condicionado\b', r'\bjanela\b',
                         r'(?<![\d.,])10(?:[. ]?000|\s*mil)\s*btu[’\']?s?\b',
                         r'(?<!\d)(?:110|127|220)\s*v(?:olts?)?\b'],
                excluir=[r'\b(?:split|port[aá]til|climatizador|kit|suporte|capa|moldura|filtro|placa|compressor|peças?|adaptador|defletor|usad[oa]|recondicionad[oa]|vitrine|bivolt)\b',
                         r'controle\s+remoto\s+(?:p/|para)|^controle\b|open[ -]?box',
                         r'\d\s*v(?:olts?)?\b.*\d\s*v\b|\d\s*[/~-]\s*\d{3}\s*v',
                         r'btu.*btu'], teto_avista=1500,
                radar=dict(ativo=True, termo=TERMO, fontes=['zoom'], herdar_limites=True))


def diagnosticar():
    loja = get_store('amazon')
    with requests.Session() as s:
        s.headers.update(HEADERS)
        for codigo in ('B0GP86P4MR', 'B0HRJ385WC'):
            try:
                resp = s.get(f'{loja.base}/dp/{codigo}', timeout=30, allow_redirects=False)
            except requests.RequestException as exc:
                print(codigo, type(exc).__name__)
                continue
            soup = BeautifulSoup(resp.text, 'html.parser')
            asin = soup.select_one('input#ASIN')
            print(codigo, 'HTTP', resp.status_code, 'ASIN correto:', bool(asin and asin.get('value') == codigo),
                  'estoque:', [tag.get_text(' ', strip=True)[:100] for tag in soup.select('#availability')[:2]],
                  'botão:', bool(soup.select_one('#add-to-cart-button:not([disabled])')))
            if resp.status_code in (429, 503):
                break


def relatorio(g):
    produto = next(p for p in g.produtos if p.key == CHAVE)
    db = g.db.conn
    for r in g.db.saude():
        if r['produto'] == CHAVE:
            print('Ar | consulta', r['loja'], r['estado'])
    diretas = db.execute('SELECT nome,loja,preco_avista,url FROM observacoes WHERE produto=? ORDER BY preco_avista', (CHAVE,)).fetchall()
    indiretas = db.execute('SELECT titulo,fonte,centavos/100.0,link FROM radar_ofertas WHERE encerrada IS NULL ORDER BY centavos').fetchall()
    for origem, ofertas in [('direto', diretas), ('radar não confirmado', indiretas)]:
        for tensao in ('110', '127', '220'):
            grupo = [r for r in ofertas if produto.matches_title(r[0]) and re.search(r'(?<!\d)' + tensao + r'\s*v', r[0], re.I)]
            print('Ar |', origem, tensao+'V', len(grupo), 'até R$ 1500:', sum(r[2] <= 1500 for r in grupo))
            for nome, loja, valor, link in grupo[:3]:
                print(loja, valor, nome[:150], link.split('?')[0])


if __name__ == '__main__':
    with patch('requests.Session.post', side_effect=AssertionError('POST proibido')) as post:
        teste_p389.main({CHAVE: cadastro()}, relatorio)
        diagnosticar()
        post.assert_not_called()
    print('FIM P3.8.10')
