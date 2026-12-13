"""Coletor da FGTEC (https://www.fgtec.com.br) — Magento 2.

Busca: https://www.fgtec.com.br/catalogsearch/result/?q=<termo>&p=<n>
Cada produto é um `form.product-item`:
  - a.product-item-link                        -> nome e link
  - [data-mage2-installments-product-id]       -> código
  - .m2c-classic-pix-price                     -> preço no PIX
  - .m2c-classic-regular-price                 -> preço no cartão (12x sem juros)
A página só mostra os produtos em estoque (o contador "22 itens" inclui os esgotados).
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from ..models import Offer

BASE = "https://www.fgtec.com.br"


def brl(texto: str) -> float | None:
    m = re.search(r"[\d.]+,\d{2}", texto or "")
    return float(m.group(0).replace(".", "").replace(",", ".")) if m else None


def search_url(term: str, page: int = 1) -> str:
    url = f"{BASE}/catalogsearch/result/?q={quote_plus(term.strip())}"
    return url if page == 1 else f"{url}&p={page}"


def parse_search_html(html: str) -> list[Offer]:
    soup = BeautifulSoup(html, "html.parser")
    cards = soup.select("form.product-item")
    if not cards and not soup.select_one("form[action*='catalogsearch']"):
        raise ValueError("FGTEC: página inesperada (bloqueada ou layout mudou)")

    offers: list[Offer] = []
    for card in cards:
        link = card.select_one("a.product-item-link[href]")
        if not link:
            continue
        url = urljoin(BASE, link["href"]).split("?")[0]
        ident = card.select_one("[data-mage2-installments-product-id]")
        code = ident.get("data-mage2-installments-product-id") if ident else url.rstrip("/").rsplit("/", 1)[-1]

        pix = card.select_one(".m2c-classic-pix-price")
        regular = card.select_one(".m2c-classic-regular-price")
        avista = brl(pix.get_text()) if pix else None
        parcelado = brl(regular.get_text()) if regular else None
        if parcelado is None and ident and ident.get("data-mage2-installments-price"):
            try:
                parcelado = round(float(ident["data-mage2-installments-price"]), 2)
            except ValueError:
                pass
        if not (avista or parcelado):
            continue

        texto = card.get_text(" ").lower()
        offers.append(
            Offer(
                store="fgtec",
                code=str(code),
                name=" ".join(link.get_text(" ").replace("­", "").split()),
                url=url,
                seller="FGTEC",
                official=True,
                price_avista=avista or parcelado,
                price_parcelado=parcelado or avista,
                available=not any(w in texto for w in ("esgotad", "indispon", "fora de estoque", "avise-me")),
            )
        )
    return offers


def fetch(session, term: str, max_pages: int = 2, delay: float = 2.0) -> list[Offer]:
    result: dict[str, Offer] = {}
    for page in range(1, max_pages + 1):
        resp = session.get(search_url(term, page), timeout=30)
        resp.raise_for_status()
        novos = [o for o in parse_search_html(resp.text) if o.code not in result]
        for o in novos:
            result[o.code] = o
        if not novos:
            break
        if page < max_pages:
            time.sleep(delay)
    return list(result.values())
