"""Coletor para lojas na plataforma Fbits / Wake Commerce (ex.: Microgem).

Busca: https://<loja>/busca?busca=<termo>&pagina=<n>
Cada produto é um `.fbits-item-lista-spot`:
  - .spotTitle                      -> nome
  - a.spot-parte-dois               -> link
  - [data-produtoid]                -> código
  - .fbits-valor                    -> preço no cartão (igual a 12x sem juros)
  - .fbits-spot-boleto-valor        -> preço no PIX/boleto
  - .spotIndisponivel               -> esgotado (sem preço)
  - .fbits-paginacao                -> páginas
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
    itens = soup.select(".fbits-item-lista-spot")
    if not itens and not soup.select_one("form[action*='busca']"):
        raise ValueError(f"{store}: página inesperada (bloqueada ou layout mudou)")

    offers: dict[str, Offer] = {}
    for it in itens:
        titulo = it.select_one(".spotTitle")
        if not titulo:
            continue
        link = it.select_one("a.spot-parte-dois[href]") or it.select_one("a[href]")
        url = urljoin(base, link["href"]).split("?")[0] if link else base
        ident = it.select_one("[data-produtoid]")
        code = (ident.get("data-produtoid") if ident else None) or url.rstrip("/").rsplit("/", 1)[-1]

        cartao = it.select_one(".fbits-valor")
        boleto = it.select_one(".fbits-spot-boleto-valor")
        parcelado = brl(cartao.get_text()) if cartao else None
        avista = brl(boleto.get_text()) if boleto else None
        if not (avista or parcelado):
            continue  # esgotado: a Fbits não mostra preço
        offers[code] = Offer(
            store=store,
            code=code,
            name=" ".join(titulo.get_text(" ").split()),
            url=url,
            seller=nome_loja,
            official=True,
            price_avista=avista or parcelado,
            price_parcelado=parcelado or avista,
            available=not it.select_one(".spotIndisponivel"),
        )

    paginas = []
    for a in soup.select(".fbits-paginacao a"):
        t = a.get_text(strip=True)
        if t.isdigit():
            paginas.append(int(t))
    return list(offers.values()), max(paginas + [1])


class FbitsStore:
    def __init__(self, store: str, base_url: str, nome: str | None = None):
        self.store = store
        self.nome = nome or store
        self.base = base_url.rstrip("/")

    def search_url(self, term: str, page: int = 1) -> str:
        url = f"{self.base}/busca?busca={quote_plus(term.strip())}"
        return url if page == 1 else f"{url}&pagina={page}"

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
