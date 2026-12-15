"""Sondagem de estrutura, sem HTML bruto, URLs, IDs ou cookies no relatório."""
import json
import re
import time
from collections import Counter
from urllib.parse import urlsplit

from bs4 import BeautifulSoup
import requests
from garimpo.__main__ import HEADERS


def destino(url):
    alvo = urlsplit(url)
    if alvo.hostname not in (None, 'www.mercadolivre.com.br', 'lista.mercadolivre.com.br'):
        return 'externo'
    path = alvo.path.lower()
    if re.search('verification|challenge|captcha|validacao|verificacao', path):
        return 'verificacao'
    if re.search('login|signin|auth', path):
        return 'login'
    return 'outro'


def marca(tag):
    classes = [c for c in tag.get('class', []) if re.fullmatch('[a-zA-Z_-]{1,36}', c)]
    return '.'.join([tag.name, *classes[:3]])


def analisar(html, termo):
    soup = BeautifulSoup(html, 'html.parser')
    texto = ' '.join(soup.stripped_strings).casefold()
    titulo = soup.title.get_text(strip=True).casefold() if soup.title else ''
    desafio = bool(re.search('just a moment|access denied|attention required|captcha|verificação', titulo)
                   or soup.select_one('#challenge-form, #challenge-running')
                   or re.search('verify you are human|verifique se você é humano', texto))
    ids, caminhos = set(), Counter()
    for a in soup.select('a[href]'):
        match = re.match(r'(?:https://(?:www\.)?terabyteshop\.com\.br)?/produto/(\d+)(?:/|$|\?)', str(a['href']))
        if match:
            ids.add(match[1])
            caminhos[' > '.join(marca(n) for n in [a, *a.parents][:5][::-1])] += 1
    moeda = re.compile(r'r\$\s*[\d.]+,\d{2}', re.I)
    precos = Counter(marca(n.parent) for n in soup.find_all(string=moeda)
                     if n.parent is not None and n.parent.name not in ('style', 'script'))
    scripts = [s.get_text() for s in soup.select('script:not([src])')]
    return dict(verificacao=desafio, termo_no_titulo=termo in titulo,
                vazio_explicito=bool(re.search('nenhum (?:produto|resultado) encontrado|não encontramos produtos', texto)),
                tamanho_texto=len(texto), ocorrencias=texto.count(termo), ids_produto=len(ids),
                precos=len(moeda.findall(texto)), caminhos=caminhos.most_common(3),
                classes_preco=precos.most_common(4), cards_antigos=len(soup.select('.pbox, .proditem')),
                dados_estruturados=len(soup.select('script[type="application/ld+json"]')),
                scripts_externos=len(soup.select('script[src]')),
                scripts_com_produtos=sum(bool(re.search(r'/produto/\d+|"(?:sku|productId|preco)"', s)) for s in scripts),
                raiz_app=bool(soup.select_one('#app, #root, #__next, #__nuxt')),
                redirecionamento_html=bool(soup.select_one('meta[http-equiv="refresh" i]')))


def main():
    with requests.Session() as sessao:
        for termo in ('5700x3d', 'ssd'):
            if termo == 'ssd':
                time.sleep(2)
            try:
                r = sessao.get('https://www.terabyteshop.com.br/busca', params={'str': termo},
                               headers=HEADERS, timeout=20, allow_redirects=False)
                print('Terabyte', termo, 'HTTP', r.status_code, 'bytes', len(r.content))
                if r.status_code != 200:
                    break
                dados = analisar(r.content, termo)
                print(json.dumps(dados, ensure_ascii=False))
                if dados['verificacao'] or dados['redirecionamento_html']:
                    break
            except requests.RequestException as exc:
                print('Terabyte', type(exc).__name__)
                break
    try:
        r = requests.get('https://lista.mercadolivre.com.br/5700x3d', headers=HEADERS,
                         timeout=20, allow_redirects=False)
        print('Mercado Livre HTTP', r.status_code, 'destino:',
              destino(r.headers['Location']) if r.is_redirect else '-')
    except (requests.RequestException, ValueError) as exc:
        print('Mercado Livre', type(exc).__name__)


if __name__ == '__main__':
    main()
