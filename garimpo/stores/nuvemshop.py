"""Coletor para lojas na plataforma Nuvemshop (ex.: Guerra Digital).

Busca: https://<loja>/search/?q=<termo>   (página N: /search/page/N/?q=...)
Cada produto é um `.js-item-product` (data-product-id) com um atributo
`data-variants` em JSON. Da primeira variante usamos:
  - price_number                        -> preço no cartão (parcelado sem juros)
  - price_with_payment_discount_short   -> preço com desconto (PIX/boleto), ex.: "R$5.779,15"
  - available / stock                   -> estoque
Nome em `.js-item-name`, link em `a.item-link`.
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from ..models import Offer


def brl(texto: str) -> float | None:
    m = re.search(r"[\d.]+,\d{2}", texto or "")
    return float(m.group(0).replace(".", "").replace(",", ".")) if m else None


def parse_search_html(html: str, store: str, base: str, nome_loja: str) -> list[Offer]:
    soup = BeautifulSoup(html, "html.parser")
    itens = soup.select(".js-item-product")
    if not itens and not soup.select_one("form[action*='search']"):
        raise ValueError(f"{store}: página inesperada (bloqueada ou layout mudou)")

    offers: list[Offer] = []
    for it in itens:
        el = it if it.has_attr("data-variants") else it.select_one("[data-variants]")
        try:
            variante = json.loads(el["data-variants"])[0]
        except (TypeError, KeyError, ValueError, IndexError):
            continue
        cartao = variante.get("price_number")
        if not cartao:
            continue
        parcelado = round(float(cartao), 2)
        avista = brl(variante.get("price_with_payment_discount_short") or "") or parcelado

        nome_el = it.select_one(".js-item-name")
        link = it.select_one("a.item-link[href]") or it.select_one("a[href]")
        nome = " ".join((nome_el.get_text(" ") if nome_el else (link.get("title", "") if link else "")).split())
        url = urljoin(base, link["href"]).split("?")[0] if link else base
        offers.append(
            Offer(
                store=store,
                code=str(it.get("data-product-id") or variante.get("product_id")),
                name=nome,
                url=url,
                seller=nome_loja,
                official=True,
                price_avista=min(avista, parcelado),
                price_parcelado=parcelado,
                available=bool(variante.get("available")) and (variante.get("stock") is None or variante.get("stock") > 0),
                promo="promoção" if variante.get("has_promotional_price") else None,
            )
        )
    return offers


class NuvemshopStore:
    def __init__(self, store: str, base_url: str, nome: str | None = None):
        self.store = store
        self.nome = nome or store
        self.base = base_url.rstrip("/")

    def search_url(self, term: str, page: int = 1) -> str:
        path = "/search/" if page == 1 else f"/search/page/{page}/"
        return f"{self.base}{path}?q={quote_plus(term.strip())}"

    def fetch(self, session, term: str, max_pages: int = 2, delay: float = 2.0) -> list[Offer]:
        result: dict[str, Offer] = {}
        for page in range(1, max_pages + 1):
            resp = session.get(self.search_url(term, page), timeout=30)
            if resp.status_code == 404 and page > 1:
                break
            resp.raise_for_status()
            novos = [o for o in parse_search_html(resp.text, self.store, self.base, self.nome) if o.code not in result]
            for o in novos:
                result[o.code] = o
            if not novos:
                break
            if page < max_pages:
                time.sleep(delay)
        return list(result.values())
