"""Coletor para lojas na plataforma Dooca (ex.: Alligator Shop).

Busca: https://<loja>/produtos?q=<termo>&page=<n>
Cada produto é um `.product-card` (a página repete os cards para celular e
computador; o código remove as duplicatas):
  - [data-product-id] / [data-product-name] / [data-product-url] -> código, nome e link
  - .f-pix .price.total             -> preço à vista no PIX
  - "em até 12x de R$ 597,05"       -> parcelado sem juros (12 x 597,05)
  - .product-out-of-stock / .no-stock -> esgotado
Algumas lojas (ex.: Enifler) só mostram o PIX na listagem: a oferta fica com so_pix=True.
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from ..models import Offer

PARCELAS_RE = re.compile(r"(\d+)\s*x\s*de\s*R\$\s*([\d.]+,\d{2})", re.IGNORECASE)


def brl(texto: str) -> float | None:
    m = re.search(r"[\d.]+,\d{2}", texto or "")
    return float(m.group(0).replace(".", "").replace(",", ".")) if m else None


def parse_search_html(html: str, store: str, base: str) -> list[Offer]:
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select(".product-card")
    if not cards and not soup.select_one("form[action*='produtos']"):
        raise ValueError(f"{store}: página inesperada (bloqueada ou layout mudou)")

    offers: dict[str, Offer] = {}
    for card in cards:
        meta = card.select_one("[data-product-id]")
        nome_el = card.select_one("p.text")
        nome = (meta.get("data-product-name") if meta else None) or (nome_el.get_text(strip=True) if nome_el else "")
        if not nome:
            continue
        link = (meta.get("data-product-url") if meta else None) or (card.select_one("a[href]") or {}).get("href", "")
        url = urljoin(base, link).split("?")[0]
        code = (meta.get("data-product-id") if meta else None) or url.rstrip("/").rsplit("/", 1)[-1]
        if code in offers:
            continue  # card duplicado (versão celular/computador)

        pix = card.select_one(".f-pix .price.total")
        avista = brl(pix.get_text()) if pix else None
        parcelado = None
        m = PARCELAS_RE.search(" ".join(card.get_text(" ").split()))
        if m:
            parcelado = round(int(m.group(1)) * brl(m.group(2)), 2)
        if avista is None:
            totais = [brl(t.get_text()) for t in card.select(".price.total")]
            avista = next((t for t in totais if t), None)

        esgotado = bool(card.select_one(".product-out-of-stock, .no-stock")) or avista is None
        offers[code] = Offer(
            store=store,
            code=code,
            name=" ".join(nome.split()),
            url=url,
            seller=store,
            official=True,
            price_avista=avista or parcelado or 0.0,
            price_parcelado=parcelado or avista or 0.0,
            available=not esgotado,
            so_pix=parcelado is None and avista is not None,
        )
    return list(offers.values())


class DoocaStore:
    def __init__(self, store: str, base_url: str, nome: str | None = None):
        self.store = store
        self.nome = nome or store
        self.base = base_url.rstrip("/")

    def search_url(self, term: str, page: int = 1) -> str:
        url = f"{self.base}/produtos?q={quote_plus(term.strip())}"
        return url if page == 1 else f"{url}&page={page}"

    def fetch(self, session, term: str, max_pages: int = 2, delay: float = 2.0) -> list[Offer]:
        result: dict[str, Offer] = {}
        for page in range(1, max_pages + 1):
            resp = session.get(self.search_url(term, page), timeout=30)
            resp.raise_for_status()
            offers = parse_search_html(resp.text, self.store, self.base)
            for o in offers:
                o.seller = self.nome
            novos = [o for o in offers if o.code not in result]
            for o in novos:
                result[o.code] = o
            if not novos:
                break
            if page < max_pages:
                time.sleep(delay)
        return [o for o in result.values() if o.price_parcelado > 0]
