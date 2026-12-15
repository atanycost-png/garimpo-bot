"""Busca pública em duas vitrines Tray. Não infere cartão a partir de parcelas."""
import re
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from .catalogo import Catalogo, ErroCatalogo, text
from ..models import Offer


class Tray(Catalogo):
    def __init__(self, key, label, loja):
        super().__init__(key, label, f"www.{key}.com.br",
                         f"/loja/busca.php?loja={loja}&palavra_busca={{q}}", ".showcase-catalog .product")

    def _proxima(self, soup, url, term, page):
        esperado = self.search_url(term) + f"&pg={page + 1}"
        return esperado if soup.find('a', href=esperado) else None

    def _ler_pagina(self, session, url):
        resp = session.get(url, timeout=30, allow_redirects=False)
        resp.raise_for_status()
        if resp.status_code == 302 and resp.headers.get('Location') == '/sem-resultados-na-busca':
            return [], None
        if resp.status_code != 200:
            raise ErroCatalogo(f"{self.label}: HTTP {resp.status_code}")
        soup = BeautifulSoup(resp.content, "html.parser")
        cards = soup.select(self.cards)
        if not cards:
            if text(soup.h1).casefold() == "desculpe, não encontramos o produto pesquisado":
                return [], None
            raise ErroCatalogo(f"{self.label}: vitrine não reconhecida")
        itens = []
        for card in cards:
            if re.search(r"produto indisponível|esse acabou|avise-me|esgotado", text(card), re.I):
                continue
            item = self.parse_card(card)
            if not item:
                raise ErroCatalogo(f"{self.label}: produto sem identificação, estoque ou preço confirmado")
            itens.append(item)
        return itens, soup

    def parse_card(self, card):
        nome = text(card.select_one('.product-name'))
        codigo = str(card.get('data-ga4-id', ''))
        link = card.select_one('a.product-info[href]')
        if not link or not nome or not re.fullmatch('[0-9]+', codigo):
            return None
        url = str(link['href'])
        if not url.startswith(self.base + '/') or not re.fullmatch(r'/[\w/-]+', urlsplit(url).path):
            return None
        if self.key == 'ciapc':
            if not card.select_one('.btn-comprar:not([disabled])'):
                return None
            preco = card.select_one('.product-price .preco-avista')
        else:
            if text(card.select_one('.ma-chip--stock')).casefold() != 'pronta entrega':
                return None
            preco = card.select_one('.product-price .display-cash .current-price')
        valor = re.sub(r'\s+', '', text(preco))
        if not re.fullmatch(r'R\$(?:\d{1,3}(?:\.\d{3})+|\d+),\d{2}', valor):
            return None
        total = float(valor[2:].replace('.', '').replace(',', '.'))
        if total <= 0:
            return None
        return Offer(self.key, codigo, nome, url, self.label, True, total, total, True, so_pix=True,
                     openbox=bool(re.search(r'open[ -]?box|recondicionad[oa]|\busad[oa]\b|vitrine', nome, re.I)))
