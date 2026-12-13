"""Coletor para lojas na plataforma Linx Commerce (ex.: Inpower).

Busca: https://<loja>/pesquisa?t=<termo>&pg=<n>
Cada produto é um `div.product-line`:
  - data-product-id                 -> código
  - data-availability               -> "I" em estoque, "O" esgotado
  - h3                              -> nome
  - a.link-product                  -> link
  - .instant-price b                -> preço à vista (PIX)
  - .sale-price span                -> preço no cartão (total, parcelado sem juros)
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from ..models import Offer


def brl(texto: str) -> float | None:
    m = re.search(r"[\d.]+,\d{2}", texto or "")
    return float(m.group(0).replace(".", "").replace(",", ".")) if m else None


def parse_search_html(html: str, store: str, base: str, nome_loja: str) -> tuple[list[Offer], int]:
    soup = BeautifulSoup(html, "html.parser")
    linhas = soup.select("div.product-line")
    if not linhas and not soup.select_one("form[action*='pesquisa']"):
        raise ValueError(f"{store}: página inesperada (bloqueada ou layout mudou)")

    offers: dict[str, Offer] = {}
    for linha in linhas:
        titulo = linha.select_one("h3")
        if not titulo:
            continue
        link = linha.select_one("a.link-product[href]") or linha.select_one("a[href]")
        url = urljoin(base, link["href"]).split("?")[0] if link else base
        code = linha.get("data-product-id") or url.rstrip("/").rsplit("/", 1)[-1]

        pix = linha.select_one(".instant-price b")
        cartao = linha.select_one(".sale-price span") or linha.select_one(".sale-price")
        avista = brl(pix.get_text()) if pix else None
        parcelado = brl(cartao.get_text()) if cartao else None
        if not (avista or parcelado):
            continue

        li = linha.find_parent("li")
        sem_compra = li is not None and "not-purchasable" in (li.get("class") or [])
        disponivel = linha.get("data-availability", "I") == "I" and not sem_compra
        offers[code] = Offer(
            store=store,
            code=code,
            name=" ".join(titulo.get_text(" ").split()),
            url=url,
            seller=nome_loja,
            official=True,
            price_avista=avista or parcelado,
            price_parcelado=parcelado or avista,
            available=disponivel,
        )

    paginas = [int(a.get_text(strip=True)) for a in soup.select("a[href*='pg=']") if a.get_text(strip=True).isdigit()]
    return list(offers.values()), max(paginas + [1])


class LinxStore:
    def __init__(self, store: str, base_url: str, nome: str | None = None):
        self.store = store
        self.nome = nome or store
        self.base = base_url.rstrip("/")

    def search_url(self, term: str, page: int = 1) -> str:
        url = f"{self.base}/pesquisa?t={quote_plus(term.strip())}"
        return url if page == 1 else f"{url}&pg={page}"

    def fetch(self, session, term: str, max_pages: int = 2, delay: float = 2.0) -> list[Offer]:
        result: list[Offer] = []
        page, total = 1, 1
        while page <= min(total, max_pages):
            resp = session.get(self.search_url(term, page), timeout=30)
            resp.raise_for_status()
            offers, total = parse_search_html(resp.text, self.store, self.base, self.nome)
            result.extend(offers)
            page += 1
            if page <= min(total, max_pages):
                time.sleep(delay)
        return result
