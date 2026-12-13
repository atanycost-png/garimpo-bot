"""Coletor da Pichau.

A Pichau usa Next.js (App Router). Os produtos da busca
(https://www.pichau.com.br/search?q=<termo>&page=<n>) vêm no HTML dentro
de blocos `self.__next_f.push([1, "<texto>"])`. Juntando esses textos temos
o "flight" do React: uma linha por registro, no formato `<id>:<json>`.
Os produtos são objetos com `name` e `pichau_prices`:
  - pichau_prices.avista      -> preço à vista (PIX)
  - pichau_prices.final_price -> preço parcelado (sem juros, até max_installments)
  - stock_status              -> IN_STOCK / OUT_OF_STOCK
  - is_openbox                -> 1 = produto open box (aberto/vitrine)
  - url_key                   -> https://www.pichau.com.br/<url_key>
A Pichau não tem marketplace: tudo é vendido por ela.
"""
from __future__ import annotations

import json
import re
import time
from urllib.parse import quote_plus

from ..models import Offer

BASE = "https://www.pichau.com.br"
PUSH_RE = re.compile(r'self\.__next_f\.push\(\[1,("(?:[^"\\]|\\.)*")\]\)')


def search_url(term: str, page: int = 1) -> str:
    url = f"{BASE}/search?q={quote_plus(term.strip())}"
    return url if page == 1 else f"{url}&page={page}"


def _flight_records(html: str):
    pushes = [json.loads(m.group(1)) for m in PUSH_RE.finditer(html)]
    if not pushes:
        raise ValueError("Pichau: dados da página não encontrados (página bloqueada ou layout mudou)")
    for line in "".join(pushes).split("\n"):
        _, sep, payload = line.partition(":")
        if not sep or not payload[:1] in "[{":
            continue
        try:
            yield json.loads(payload)
        except ValueError:
            continue


def _walk(obj, products: list, meta: list, depth: int = 0) -> None:
    if depth > 80:
        return
    if isinstance(obj, list):
        for x in obj:
            _walk(x, products, meta, depth + 1)
    elif isinstance(obj, dict):
        if obj.get("pichau_prices") and obj.get("name"):
            products.append(obj)
            return
        if "page_info" in obj and "total_count" in obj:
            meta.append(obj["page_info"] or {})
        for v in obj.values():
            if isinstance(v, (dict, list)):
                _walk(v, products, meta, depth + 1)


def parse_search_html(html: str) -> tuple[list[Offer], int]:
    products: list[dict] = []
    meta: list[dict] = []
    for rec in _flight_records(html):
        _walk(rec, products, meta)

    if not products and not meta:
        raise ValueError("Pichau: busca sem dados (página bloqueada ou layout mudou)")

    offers: dict[str, Offer] = {}
    for p in products:
        prices = p.get("pichau_prices") or {}
        avista = _num(prices.get("avista"))
        parcelado = _num(prices.get("final_price"))
        if not avista and not parcelado:
            continue
        code = str(p.get("id") or p.get("sku"))
        offers[code] = Offer(
            store="pichau",
            code=code,
            name=(p.get("name") or "").strip(),
            url=f"{BASE}/{p.get('url_key', '')}",
            seller="Pichau",
            official=True,
            price_avista=avista or parcelado,
            price_parcelado=parcelado or avista,
            so_pix=not parcelado,
            available=p.get("stock_status") == "IN_STOCK",
            promo="promoção" if p.get("special_price") else None,
            openbox=bool(p.get("is_openbox")),
        )

    pages = (meta[0].get("total_pages") if meta else None) or 1
    return list(offers.values()), int(pages)


def fetch(session, term: str, max_pages: int = 2, delay: float = 3.0) -> list[Offer]:
    result: list[Offer] = []
    page, total = 1, 1
    while page <= min(total, max_pages):
        resp = session.get(search_url(term, page), timeout=30)
        resp.raise_for_status()
        offers, total = parse_search_html(resp.text)
        result.extend(offers)
        page += 1
        if page <= min(total, max_pages):
            time.sleep(delay)
    return result


def _num(v) -> float | None:
    try:
        f = round(float(v), 2)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None
