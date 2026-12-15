"""Coletor genérico para lojas na plataforma VTEX (ex.: WAZ).

Lojas VTEX expõem a API pública de catálogo:
  GET https://<loja>/api/catalog_system/pub/products/search?ft=<termo>&_from=0&_to=49
Cada produto tem `items[].sellers[].commertialOffer` com:
  - Price              -> preço no cartão / boleto (parcelado sem juros)
  - AvailableQuantity  -> estoque
  - PromotionTeasers   -> promoções; o desconto do PIX costuma vir como
                          "Pix 15%" (PaymentMethodId 125, PercentualDiscount 15)
O cabeçalho `resources: 0-49/123` informa o total de resultados.

Para usar uma loja VTEX que não está registrada, use no config a loja
"vtex:dominio.com.br" (ex.: buscas: {"vtex:www.minhaloja.com.br": ["termo"]}).
"""
from __future__ import annotations

import re
import time
from urllib.parse import quote

from ..models import Offer

PIX_PAYMENT_ID = "125"
PAGE = 50  # a API devolve no máximo 50 por chamada


def _pix_discount(offer: dict) -> float:
    """Maior desconto percentual de PIX anunciado nas promoções (0 a 1)."""
    best = 0.0
    for promo in offer.get("PromotionTeasers") or []:
        params = (promo.get("Conditions") or {}).get("Parameters") or []
        is_pix = "pix" in (promo.get("Name") or "").lower() or any(
            p.get("Name") == "PaymentMethodId" and str(p.get("Value")) == PIX_PAYMENT_ID for p in params
        )
        if not is_pix:
            continue
        for eff in (promo.get("Effects") or {}).get("Parameters") or []:
            if eff.get("Name") == "PercentualDiscount":
                try:
                    best = max(best, float(eff.get("Value")) / 100)
                except (TypeError, ValueError):
                    pass
    return best


def parse_products(products: list, store: str) -> list[Offer]:
    offers: list[Offer] = []
    for p in products:
        for item in p.get("items") or []:
            sellers = item.get("sellers") or []
            seller = next((s for s in sellers if s.get("sellerDefault")), sellers[0] if sellers else None)
            if not seller:
                continue
            co = seller.get("commertialOffer") or {}
            price = co.get("Price") or 0
            if price <= 0:
                continue
            parcelado = round(float(price), 2)
            avista = round(parcelado * (1 - _pix_discount(co)), 2)
            # algumas lojas têm "Pix" como forma de pagamento nas parcelas
            for inst in co.get("Installments") or []:
                if "pix" in (inst.get("PaymentSystemName") or "").lower() and inst.get("NumberOfInstallments") == 1:
                    avista = min(avista, round(float(inst.get("Value") or avista), 2))
            name = (item.get("nameComplete") or p.get("productName") or "").strip()
            offers.append(
                Offer(
                    store=store,
                    code=str(item.get("itemId") or p.get("productId")),
                    name=name,
                    url=p.get("link") or "",
                    seller=seller.get("sellerName") or store,
                    official=str(seller.get("sellerId")) == "1",
                    price_avista=avista,
                    price_parcelado=parcelado,
                    available=bool(co.get("IsAvailable")) and (co.get("AvailableQuantity") or 0) > 0,
                    promo=None,
                )
            )
    return offers


def _total(resources: str | None) -> int | None:
    # "0-49/123" -> 123
    try:
        return int(resources.split("/")[1]) if resources else None
    except (AttributeError, IndexError, ValueError):
        return None


class VtexStore:
    def __init__(self, store: str, base_url: str):
        self.store = store
        self.base = base_url.rstrip("/")
        if not self.base.startswith("http"):
            self.base = "https://" + self.base

    def search_url(self, term: str, start: int) -> str:
        return (
            f"{self.base}/api/catalog_system/pub/products/search"
            f"?ft={quote(term.strip())}&_from={start}&_to={start + PAGE - 1}"
        )

    def fetch(self, session, term: str, max_pages: int = 2, delay: float = 2.0) -> list[Offer]:
        result: list[Offer] = []
        for page in range(max_pages):
            resp = session.get(self.search_url(term, page * PAGE), timeout=30)
            if resp.status_code not in (200, 206):
                resp.raise_for_status()
            data = resp.json()
            if not isinstance(data, list):
                raise ValueError(f"VTEX {self.store}: resposta inesperada da API")
            result.extend(parse_products(data, self.store))
            total = _total(resp.headers.get("resources"))
            if not data or total is None or (page + 1) * PAGE >= total:
                break
            time.sleep(delay)
        return result

class Waz(VtexStore):
    def fetch_product(self, session, code):
        if not re.fullmatch(r"[A-Za-z0-9_-]+", str(code)):
            raise ValueError("WAZ: identificador inválido")
        url = f"{self.base}/{code}/p"
        resp = session.get(f"{self.base}/api/catalog_system/pub/products/search/{code}/p",
                           timeout=30, allow_redirects=False)
        resp.raise_for_status()
        data = resp.json()
        if (resp.status_code not in (200, 206) or not isinstance(data, list) or len(data) != 1
                or not isinstance(data[0], dict) or data[0].get("link") != url):
            raise ValueError("WAZ: não foi possível confirmar a URL do produto")
        return parse_products(data, self.store)