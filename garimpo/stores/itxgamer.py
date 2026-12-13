"""Coletor da ITX Gamer (https://www.itxgamer.com.br).

Busca: https://www.itxgamer.com.br/busca/<termo>?qtdPag=48&pag=<n>
Cada produto é um `li.showcase-item`:
  - .card-header a[title]          -> nome completo e link
  - .showcase-prices_price b       -> preço à vista no PIX
  - .showcase-prices_plots         -> "ou até 18x de R$ 307,12 sem juros"
  - .search-options-pagination     -> números das páginas
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote, urljoin

from bs4 import BeautifulSoup

from ..models import Offer

BASE = "https://www.itxgamer.com.br"
POR_PAGINA = 48
PARCELAS_RE = re.compile(r"(\d+)\s*x\s*de\s*R\$\s*([\d.]+,\d{2})", re.IGNORECASE)


def brl(texto: str) -> float | None:
    m = re.search(r"[\d.]+,\d{2}", texto or "")
    return float(m.group(0).replace(".", "").replace(",", ".")) if m else None


def search_url(term: str, page: int = 1) -> str:
    return f"{BASE}/busca/{quote(term.strip())}?qtdPag={POR_PAGINA}&pag={page}"


def parse_search_html(html: str) -> tuple[list[Offer], int]:
    soup = BeautifulSoup(html, "html.parser")
    itens = soup.select("li.showcase-item")
    if not itens and not soup.select_one(".search-options-pagination, .showcase-list, title"):
        raise ValueError("ITX Gamer: página inesperada (bloqueada ou layout mudou)")

    offers: dict[str, Offer] = {}
    for li in itens:
        a = li.select_one(".card-header a[href]") or li.select_one("a.showcase-product_link[href]")
        if not a:
            continue
        nome = " ".join((a.get("title") or a.get_text(" ")).split())
        url = urljoin(BASE, a["href"]).split("?")[0]
        code = url.rstrip("/").rsplit("/", 1)[-1]

        preco = li.select_one(".showcase-prices_price b")
        avista = brl(preco.get_text()) if preco else None
        parcelado = None
        plots = li.select_one(".showcase-prices_plots")
        if plots:
            m = PARCELAS_RE.search(" ".join(plots.get_text(" ").split()))
            if m:
                parcelado = round(int(m.group(1)) * brl(m.group(2)), 2)

        texto = li.get_text(" ").lower()
        disponivel = avista is not None and not any(w in texto for w in ("esgotad", "indispon", "avise-me"))
        offers[code] = Offer(
            store="itxgamer",
            code=code,
            name=nome,
            url=url,
            seller="ITX Gamer",
            official=True,
            price_avista=avista or parcelado or 0.0,
            price_parcelado=parcelado or avista or 0.0,
            available=disponivel,
            promo="promoção" if li.select_one(".showcase-offer-tag, .showcase-prices_strike") else None,
        )

    numeros = []
    for link in soup.select(".search-options-pagination a"):
        m = re.search(r"\d+", link.get_text())
        if m:
            numeros.append(int(m.group(0)))
    return list(offers.values()), max(numeros + [1])


def fetch(session, term: str, max_pages: int = 2, delay: float = 2.0) -> list[Offer]:
    result: list[Offer] = []
    page, total = 1, 1
    while page <= min(total, max_pages):
        resp = session.get(search_url(term, page), timeout=30)
        if resp.status_code == 404:
            break  # a ITX responde 404 quando a busca não encontra nada
        resp.raise_for_status()
        offers, total = parse_search_html(resp.text)
        result.extend(o for o in offers if o.price_parcelado > 0)
        page += 1
        if page <= min(total, max_pages):
            time.sleep(delay)
    return result
