"""Hardstore: catálogo público, estoque explícito e valor à vista."""
import re

from bs4 import BeautifulSoup

from .catalogo import Catalogo, ErroCatalogo, text
from ..models import Offer


class Hardstore(Catalogo):
    def __init__(self):
        super().__init__('hardstore', 'Hardstore', 'hardstore.com.br',
                         '/shop/catalog?filter_search={q}', '.products-list__item .product-card')

    def _proxima(self, soup, url, term, page):
        esperado = self.search_url(term) + f'&page={page + 1}'
        relativo = esperado[len(self.base):]
        return esperado if soup.find('a', href=[esperado, relativo]) else None

    def _ler_pagina(self, session, url):
        resp = session.get(url, timeout=30, allow_redirects=False)
        resp.raise_for_status()
        if resp.status_code != 200:
            raise ErroCatalogo(f'Hardstore: HTTP {resp.status_code}')
        soup = BeautifulSoup(resp.text, 'html.parser')
        cards = soup.select(self.cards)
        if not cards:
            if text(soup.select_one('.products-view__empty-title')) == 'Nenhum item encontrado com esta pesquisa':
                return [], None
            raise ErroCatalogo('Hardstore: catálogo não reconhecido')
        itens = []
        for card in cards:
            estoque = text(card.select_one('.product-card__availability span')).casefold()
            if estoque in ('esgotado', 'encomenda'):
                continue
            if estoque != 'em estoque':
                raise ErroCatalogo('Hardstore: estoque não confirmado')
            itens.append(self.parse_card(card))
        return itens, soup

    def parse_card(self, card):
        link = card.select_one('.product-card__name a[href]')
        caminho = str(link['href']) if link else ''
        codigo = re.search(r'\bID:\s*([0-9]+)\b', text(card.select_one('.product-card__rating-legend')))
        if not codigo or not text(link) or not re.fullmatch(r'/shop/products/[\w-]+', caminho):
            raise ErroCatalogo('Hardstore: produto não identificado')
        bloco = card.select_one('.oferta-precos__por')
        if not bloco or text(bloco.select_one('small')).casefold() != 'à vista':
            raise ErroCatalogo('Hardstore: modalidade não confirmada')
        valor = text(bloco.select_one('.oferta-precos__valor'))
        m = re.fullmatch(r'R\$\s*((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})', valor)
        preco = float(m[1].replace('.', '').replace(',', '.')) if m else 0
        if preco <= 0:
            raise ErroCatalogo('Hardstore: valor à vista inválido')
        nome = text(link)
        return Offer(self.key, codigo[1], nome, self.base + caminho, self.label, True, preco, preco, True,
                     so_pix=True, openbox=bool(re.search(r'open[ -]?box|vitrine|recondicionad[oa]|\busad[oa]\b', nome, re.I)))
