"""Comparadores opcionais: somente preços anunciados, sem abrir o destino comercial."""
import json
import re
from datetime import datetime, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from .descoberta import Candidato, _normalizar, corresponde

SETUP = 'https://setupbarato.com.br'
PROMO = 'https://promotech.app.br'
MOEDA = re.compile(r'R\$\s*((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})')


def pagina(url, headers, termo=None):
    resp = requests.get(url, headers=headers, params={'q': termo} if termo else None,
                        timeout=15, allow_redirects=False)
    resp.raise_for_status()
    if resp.status_code != 200:
        raise ValueError('Comparador: resposta inesperada')
    return BeautifulSoup(resp.text, 'html.parser')


def texto(tag):
    return ' '.join(tag.get_text(' ', strip=True).split()) if tag else ''


def valor(preco):
    match = MOEDA.fullmatch(preco)
    return Decimal(match[1].replace('.', '').replace(',', '.')) if match else Decimal(0)


def setupbarato(termo, headers):
    soup = pagina(SETUP + '/produtos', headers, termo)
    agora = datetime.now(ZoneInfo('America/Sao_Paulo'))
    itens = {}
    indisponiveis = set()
    conflitos = set()
    reconhecidos = 0
    for card in soup.select('article'):
        links = card.select('a[href^="/produto/"]')
        if len(links) != 1:
            continue
        caminho = str(links[0]['href'])
        codigo = re.fullmatch(r'/produto/([a-z0-9]{12,48})', caminho)
        titulo = texto(links[0])
        if not codigo or not titulo:
            continue
        linhas = [texto(p) for p in card.select('p')]
        if 'Indisponível no momento' in linhas:
            reconhecidos += 1
            indisponiveis.add(codigo[1])
            continue
        if 'Disponível no momento' not in linhas:
            continue
        lojas = card.select('.store-logo-tile[title]')
        precos = [valor(p) for p in linhas if MOEDA.fullmatch(p)]
        datas = [p for p in linhas if p.startswith('Coletado em ')]
        if len(lojas) != 1 or len(precos) != 1 or precos[0] <= 0 or len(datas) != 1:
            continue
        loja = _normalizar(str(lojas[0]['title']))
        if not loja:
            continue
        try:
            coleta = datetime.strptime(datas[0], 'Coletado em %d/%m/%Y às %H:%M').replace(tzinfo=agora.tzinfo)
        except ValueError:
            continue
        reconhecidos += 1
        if not timedelta() <= agora - coleta <= timedelta(hours=24) or not corresponde(termo, titulo):
            continue
        # Coleta não é data de publicação. O link vai ao comparador, não ao checkout.
        chave = (loja, codigo[1])
        if chave in itens and itens[chave].preco != float(precos[0]):
            conflitos.add(chave)
        itens[chave] = Candidato(loja, 'SetupBarato', codigo[1], titulo, float(precos[0]), SETUP + caminho)
    if not reconhecidos:
        raise ValueError('SetupBarato: nenhum cartão reconhecido')
    return [item for chave, item in itens.items()
            if chave not in conflitos and item.codigo not in indisponiveis]


def promotech(termo, headers, filtro):
    from .descoberta import _USADO, gpu_matches
    busca = pagina(PROMO + '/busca', headers, termo)
    candidatos = []
    vistos = 0
    for a in busca.select('a[href*="/modelo/"]'):
        path = str(a['href'])
        match = re.fullmatch(r'/produtos/[a-z0-9-]+/modelo/([a-z0-9]+)/[a-z0-9-]+', path)
        nome = texto(a.select_one('h3'))
        if not match or not nome:
            continue
        if 'Produto indisponível' in texto(a):
            vistos += 1
            continue
        precos = [valor(str(x).strip()) for x in a.stripped_strings if MOEDA.fullmatch(str(x).strip())]
        if not precos or precos[0] <= 0 or 'Ver Ofertas' not in texto(a):
            continue
        vistos += 1
        if not corresponde(termo, nome) or _USADO.search(nome):
            continue
        if filtro.gpu and not gpu_matches(nome, filtro.gpu, filtro.vram_gb):
            continue
        candidatos.append((precos[0], match[1], nome, PROMO + path))
    if not vistos:
        raise ValueError('Promotech: nenhum modelo reconhecido')
    if not candidatos:
        return []
    # Limite de uma página de detalhe por termo. Nunca seguir links comerciais.
    preco, codigo, titulo, url = min(candidatos)
    detalhe = pagina(url, headers)
    produtos = []
    for script in detalhe.select('script[type="application/ld+json"]'):
        doc = json.loads(script.get_text(), parse_float=Decimal)
        if isinstance(doc, dict) and doc.get('@type') == 'Product' and doc.get('url') == url:
            produtos.append(doc)
    if len(produtos) != 1 or produtos[0].get('name') != titulo:
        raise ValueError('Promotech: modelo divergente')
    info = produtos[0].get('offers')
    if (not isinstance(info, dict) or info.get('@type') != 'AggregateOffer'
            or info.get('priceCurrency') != 'BRL' or info.get('availability') != 'https://schema.org/InStock'
            or type(info.get('offerCount')) is not int or info['offerCount'] < 1
            or info.get('lowPrice') != preco):
        raise ValueError('Promotech: preço ou disponibilidade divergente')
    lojas = set()
    for p in detalhe.select('p'):
        rotulo = re.fullmatch(r'À vista [•·] (.{1,70})', texto(p))
        if rotulo and texto(p.parent).endswith(texto(p)):
            cifra = texto(p.parent).removesuffix(texto(p)).strip()
            if valor(cifra) == preco:
                lojas.add(_normalizar(rotulo[1]))
    if len(lojas) != 1 or not all(lojas):
        raise ValueError('Promotech: loja à vista não confirmada')
    return [Candidato(lojas.pop(), 'Promotech', codigo, titulo, float(preco), url)]
