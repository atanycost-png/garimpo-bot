"""Coletor da KaBuM.

As páginas da KaBuM trazem um JSON embutido em <script id="__NEXT_DATA__">.

Busca (https://www.kabum.com.br/busca/<termo>):
  props.pageProps.data(.catalogServer.data[])  -> lista de produtos
  (às vezes `data` vem como texto JSON e precisa de um segundo json.loads;
   algumas buscas são montadas no navegador e não trazem a lista: aí use
   o código do produto em `codigos:` no config)
  - price             -> preço parcelado (10x sem juros)
  - priceWithDiscount -> preço à vista (PIX)
  - offer             -> oferta relâmpago ativa (costuma ser mais barata)
  - sellerId 0        -> vendido pela KaBuM (senão é parceiro do marketplace)

Produto (https://www.kabum.com.br/produto/<código>):
  props.pageProps.product.prices.{price, priceWithDiscount}  (já com a oferta)
"""
from __future__ import annotations

import json
import logging
import re
import time
from urllib.parse import quote

from ..models import Offer

log = logging.getLogger(__name__)

BASE = "https://www.kabum.com.br"
NEXT_DATA_RE = re.compile(r'<script id="__NEXT_DATA__"[^>]*>(.*?)</script>', re.DOTALL)


def search_url(term: str, page: int = 1, page_size: int = 100) -> str:
    slug = quote(term.strip().lower().replace(" ", "-"))
    return f"{BASE}/busca/{slug}?page_number={page}&page_size={page_size}"


def product_url(code: str | int) -> str:
    return f"{BASE}/produto/{code}"


def _next_data(html: str) -> dict:
    m = NEXT_DATA_RE.search(html)
    if not m:
        raise ValueError("KaBuM: __NEXT_DATA__ não encontrado (página bloqueada ou layout mudou)")
    return json.loads(m.group(1))


# ---------------------------------------------------------------- busca
def parse_search_html(html: str, now: float | None = None) -> tuple[list[Offer], int]:
    """Devolve (ofertas, total_de_páginas) a partir do HTML da busca."""
    data = _next_data(html)["props"]["pageProps"].get("data") or {}
    if isinstance(data, str):
        data = json.loads(data)
    catalog = data.get("catalogServer")
    if not catalog:
        log.warning("KaBuM: busca sem lista de produtos no HTML (use `codigos:` para este item)")
        return [], 1
    now = time.time() if now is None else now

    offers: list[Offer] = []
    for item in catalog.get("data") or []:
        avista = _num(item.get("priceWithDiscount"))
        parcelado = _num(item.get("price"))

        oferta = item.get("offer") or None
        oferta_nome = None
        if oferta and _offer_active(oferta.get("startsAt"), oferta.get("endsAt"), now):
            o_avista = _num(oferta.get("priceWithDiscount"))
            o_parcelado = _num(oferta.get("price"))
            if o_avista and (not avista or o_avista < avista):
                avista = o_avista
            if o_parcelado and (not parcelado or o_parcelado < parcelado):
                parcelado = o_parcelado
            oferta_nome = oferta.get("name")

        if not avista and not parcelado:
            continue

        offers.append(
            Offer(
                store="kabum",
                code=str(item["code"]),
                name=(item.get("name") or "").strip(),
                url=f"{BASE}/produto/{item['code']}/{item.get('friendlyName', '')}",
                seller=item.get("sellerName") or "",
                official=item.get("sellerId") in (0, None),
                price_avista=avista or parcelado,
                price_parcelado=parcelado or avista,
                so_pix=not parcelado,
                available=bool(item.get("available")),
                promo=oferta_nome,
            )
        )

    pages = (catalog.get("pagination") or {}).get("total") or 1
    return offers, int(pages)


def fetch(session, term: str, max_pages: int = 2, delay: float = 3.0) -> list[Offer]:
    """Busca `term` na KaBuM e devolve as ofertas das primeiras páginas."""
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


# -------------------------------------------------------------- produto
def parse_product_html(html: str) -> Offer | None:
    p = _next_data(html)["props"]["pageProps"].get("product")
    if not p:
        return None
    prices = p.get("prices") or {}
    avista = _num(prices.get("priceWithDiscount"))
    parcelado = _num(prices.get("price")) or _num(p.get("price"))
    if not avista and not parcelado:
        return None
    oferta = p.get("offer") or None
    return Offer(
        store="kabum",
        code=str(p["id"]),
        name=(p.get("title") or "").strip(),
        url=f"{BASE}/produto/{p['id']}/{p.get('friendlyName', '')}",
        seller=p.get("sellerName") or "",
        official=p.get("sellerId") in (0, None),
        price_avista=avista or parcelado,
        price_parcelado=parcelado or avista,
        so_pix=not parcelado,
        available=bool(p.get("available")),
        promo=oferta.get("campaignName") if isinstance(oferta, dict) else None,
    )


def fetch_product(session, code: str | int) -> list[Offer]:
    resp = session.get(product_url(code), timeout=30)
    resp.raise_for_status()
    o = parse_product_html(resp.text)
    if o and o.code != str(code):
        raise ValueError("KaBuM: página retornou outro código de produto")
    return [o] if o else []


# ---------------------------------------------------------------- util
def _num(v) -> float | None:
    try:
        f = round(float(v), 2)
        return f if f > 0 else None
    except (TypeError, ValueError):
        return None


def _offer_active(start, end, now: float) -> bool:
    if start and now < start:
        return False
    if end and now > end:
        return False
    return True