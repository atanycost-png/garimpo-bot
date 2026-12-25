'''Ensaio descartável: quarto produto e diagnóstico dos ASINs da RTX.'''
from unittest.mock import patch

import requests
from bs4 import BeautifulSoup
from garimpo.__main__ import HEADERS, get_store
from scripts import teste_p389

TERMO = 'ar condicionado janela 10000 btus'
CHAVE = 'ar-janela-10000-127v'


def cadastro():
    return dict(nome='Ar-condicionado de janela 10.000 BTUs 127 V', auto=False,
                buscas={loja: [TERMO] for loja in ('amazon', 'kabum')},
                incluir=[r'\bar[ -]*condicionado\b', r'\bjanela\b',
                         r'(?<![\d.,])10(?:[. ]?000|\s*mil)\s*btu[’\']?s?\b',
                         r'(?<!\d)127\s*v(?:olts?)?\b'],
                excluir=[r'\b(?:split|port[aá]til|climatizador|kit|suporte|capa|moldura|filtro|placa|compressor|peças?|adaptador|defletor|usad[oa]|recondicionad[oa]|vitrine|bivolt)\b',
                         r'controle\s+remoto\s+(?:p/|para)|^controle\b|open[ -]?box',
                         r'(?<!\d)(?:110|220|230|240)\s*v(?:olts?)?\b|\d\s*[/~-]\s*\d{3}\s*v',
                         r'btu.*btu'],
                radar=dict(ativo=True, termo=TERMO, fontes=['zoom']))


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
    diretas = db.execute('SELECT nome,loja,preco_avista,url,CASE WHEN so_pix=0 THEN preco_parcelado END '
                         'FROM observacoes WHERE produto=? ORDER BY preco_avista', (CHAVE,)).fetchall()
    assert all(produto.matches_title(r[0]) for r in diretas)
    cartao = sorted((r for r in diretas if r[4] is not None), key=lambda r: r[4])
    print('Ar 127 V | diretas:', len(diretas), '| com parcelamento confirmado:', len(cartao))
    for nome, loja, vista, link, total in diretas:
        print(loja, 'à vista:', vista, '| total sem juros:', total if total is not None else 'não confirmado',
              nome[:150], link.split('?')[0])
    if cartao:
        print('Menor total sem juros confirmado:', cartao[0][4], cartao[0][3].split('?')[0])
    indiretas = db.execute('SELECT titulo,fonte,centavos/100.0 FROM radar_ofertas '
                           'WHERE encerrada IS NULL ORDER BY centavos').fetchall()
    for nome, fonte, valor in indiretas:
        if produto.matches_title(nome):
            print('Ar 127 V | radar não confirmado:', fonte, valor, nome[:150])


if __name__ == '__main__':
    with patch('requests.Session.post', side_effect=AssertionError('POST proibido')) as post:
        teste_p389.main({CHAVE: cadastro()}, relatorio)
        diagnosticar()
        post.assert_not_called()
    print('FIM P3.8.10')
