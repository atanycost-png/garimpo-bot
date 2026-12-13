"""Coletor da Patoloco (https://patoloco.com.br).

Busca: https://patoloco.com.br/busca/?buscar-por=<termo>   (página N: /busca/N?buscar-por=...)
Cada produto é um <article class="product">:
  - h3.tit                          -> nome
  - primeiro <a href>               -> link do produto
  - input name="produto_variacao_id[1234]" -> código
  - .price-new .h1                  -> preço à vista (PIX/boleto)
  - .price-installment              -> "em até 12x de R$ 328,25" (parcelado sem juros)
  - sem preço + "PRODUTO INDISPONÍVEL" -> esgotado
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote_plus, urljoin

from bs4 import BeautifulSoup

from ..models import Offer

BASE = "https://patoloco.com.br"
PARCELAS_RE = re.compile(r"(\d+)\s*x\s*de\s*R\$\s*([\d.]+,\d{2})", re.IGNORECASE)


def search_url(term: str, page: int = 1) -> str:
    path = "/busca/" if page == 1 else f"/busca/{page}"
    return f"{BASE}{path}?buscar-por={quote_plus(term.strip())}"


def brl(texto: str) -> float | None:
    m = re.search(r"[\d.]+,\d{2}", texto or "")
    if not m:
        return None
    return float(m.group(0).replace(".", "").replace(",", "."))


def parse_search_html(html: str) -> tuple[list[Offer], int]:
    soup = BeautifulSoup(html, "html.parser")
    artigos = soup.select("article.product")
    if not artigos and not soup.select_one("form[action*='busca']"):
        raise ValueError("Patoloco: página inesperada (bloqueada ou layout mudou)")

    offers: list[Offer] = []
    for art in artigos:
        titulo = art.select_one("h3.tit")
        if not titulo:
            continue
        inp = art.select_one("input[name^='produto_variacao_id']")
        link = art.select_one("a[href]")
        url = urljoin(BASE, link["href"]).split("?")[0] if link else BASE
        code = re.search(r"\d+", inp["name"]).group(0) if inp else url.rstrip("/").rsplit("/", 1)[-1]

        avista = brl(art.select_one(".price-new .h1").get_text() if art.select_one(".price-new .h1") else "")
        parcelado = None
        inst = art.select_one(".price-installment")
        if inst:
            m = PARCELAS_RE.search(" ".join(inst.get_text(" ").split()))
            if m:
                parcelado = round(int(m.group(1)) * brl(m.group(2)), 2)

        disponivel = avista is not None and "indispon" not in art.get_text(" ").lower()
        offers.append(
            Offer(
                store="patoloco",
                code=code,
                name=" ".join(titulo.get_text(" ").split()),
                url=url,
                seller="Patoloco",
                official=True,
                price_avista=avista or parcelado or 0.0,
                price_parcelado=parcelado or avista or 0.0,
                available=disponivel,
                promo="promoção" if art.select_one(".tag-promotion-2, .price-old") else None,
            )
        )

    paginas = [int(a.get_text(strip=True)) for a in soup.select(".pagination a") if a.get_text(strip=True).isdigit()]
    return offers, max(paginas + [1])


def fetch(session, term: str, max_pages: int = 2, delay: float = 2.0) -> list[Offer]:
    result: list[Offer] = []
    page, total = 1, 1
    while page <= min(total, max_pages):
        resp = session.get(search_url(term, page), timeout=30)
        resp.raise_for_status()
        offers, total = parse_search_html(resp.text)
        result.extend(o for o in offers if o.price_parcelado > 0)
        page += 1
        if page <= min(total, max_pages):
            time.sleep(delay)
    return result
