"""Buscas em catálogos HTML. Nunca usar o valor de uma parcela como preço total."""
import json
import re
import time
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import quote_plus, urljoin, urlsplit

from bs4 import BeautifulSoup

from ..models import Offer


def text(node):
    return " ".join(node.stripped_strings) if node else ""


def money(node):
    match = re.search(r"[\d.]+,\d{2}", text(node))
    if match:
        return float(match[0].replace(".", "").replace(",", "."))


def amount(value):
    if re.fullmatch(r"\d+(?:\.\d+)?", value or ""):
        return round(float(value), 2)


def magento_prices(card):
    pix = money(card.select_one(".m2c-classic-pix-price, .price-boleto, .price-pix, .pix-price"))
    regular = money(card.select_one(".m2c-classic-regular-price"))
    widget = card.select_one("[data-mage2-installments-price]")
    if widget:
        base = amount(widget["data-mage2-installments-price"])
        config = json.loads(widget.get("data-mage2-installments-config") or "{}")
        # Powertec renderiza o PIX no navegador a partir do desconto do item.
        for discount in config.get("discounts") or []:
            if base and not pix and discount.get("title", "").lower() == "pix":
                pct = Decimal(str(discount["percentage"]))
                if 0 < pct < 100:
                    pix = float((Decimal(str(base)) * (100 - pct) / 100).quantize(
                        Decimal("0.01"), rounding=ROUND_HALF_UP))
        if config.get("interestRates") == []:
            regular = regular or base
        return pix or base, regular
    final = card.select_one('[data-price-type="finalPrice"]')
    if final:
        regular = regular or amount(final.get("data-price-amount")) or money(final)
    return pix or regular, regular


class Catalogo:
    def __init__(self, key, label, host, path, cards):
        self.key = key
        self.label = label
        self.base = "https://" + host
        self.path = path
        self.cards = cards

    def search_url(self, term):
        query = quote_plus(term.strip())
        if self.key == "mercadolivre":
            query = query.replace("+", "-")
        return self.base + self.path.format(q=query)

    def fetch(self, session, term, max_pages=2, delay=2.0):
        offers = {}
        url = self.search_url(term)
        for page in range(1, max_pages + 1):
            if page > 1:
                time.sleep(delay)
            response = session.get(url, timeout=30)
            response.raise_for_status()
            if self.key == "mercadolivre" and urlsplit(getattr(response, "url", url)).path == "/gz/account-verification":
                raise ValueError("Mercado Livre: busca bloqueada por verificação de conta")
            soup = BeautifulSoup(response.text, "html.parser")
            cards = soup.select(self.cards)
            if not cards and re.search(r"nenhum resultado|não encontramos resultados|"
                                       r"não retornou resultados|não há anúncios|nenhum produto encontrado",
                                       text(soup), re.I):
                break
            items = [o for card in cards if (o := self.parse_card(card))]
            # A Powertec troca o formulário por uma div sem preço quando esgota.
            sold_out = self.key == "powertec" and cards and all(
                "fora de estoque" in text(card).lower() for card in cards
            )
            if not items and not sold_out:
                raise ValueError(f"{self.label}: página bloqueada ou layout mudou")
            before = len(offers)
            offers.update((o.code, o) for o in items)
            if items and len(offers) == before:
                break
            link = soup.select_one('a[rel~=next], a.next, a.s-pagination-next, '
                                   'a[aria-label*="próxima" i], .andes-pagination__button--next a, '
                                   'a[data-testid="pagination-next"]')
            if not link or not link.get("href"):
                break
            url = urljoin(url, str(link["href"]))
            if urlsplit(url)[:2] != urlsplit(self.base)[:2]:
                break
        return list(offers.values())

    def parse_card(self, card):
        official = self.key in ("powertec", "gigantec", "terabyte")
        seller = self.label if official else "Vendedor não informado"
        regular = None
        if self.key in ("powertec", "gigantec"):
            link = card.select_one("a.product-item-link[href], .product-name a[href]")
            if not link:
                return None
            name, href = text(link), link["href"]
            ident = card.select_one("[data-mage2-installments-product-id]")
            code = ident["data-mage2-installments-product-id"] if ident else card.get("data-sku")
            pix, regular = magento_prices(card)
        elif self.key == "terabyte":
            link = card.select_one('a.prod-name[href], a[href*="/produto/"]')
            if not link:
                return None
            name = text(card.select_one(".prod-name, h2")) or link.get("title") or text(link)
            href = link["href"]
            ident = re.search(r"/produto/(\d+)", href)
            code = ident[1] if ident else None
            pix = money(card.select_one(".prod-new-price, .prod-price, .pbox-price"))
        elif self.key == "amazon":
            code = card.get("data-asin", "")
            if not re.fullmatch(r"[A-Z0-9]{10}", code):
                return None
            href, name = f"/dp/{code}", text(card.select_one("h2"))
            pix = money(card.select_one(".a-price:not(.a-text-price) .a-offscreen"))
        elif self.key == "magalu":
            link = card if card.has_attr("href") else card.select_one("a[href]")
            if not link:
                return None
            href = link["href"]
            ident = re.search(r"/p/([^/?#]+)", href)
            code = ident[1] if ident else None
            name = text(card.select_one('[data-testid="product-title"], h2'))
            pix = money(card.select_one('[data-testid="price-value"]'))
            vendor = text(card.select_one('[data-testid="seller-name"], [data-testid="seller"]'))
            if vendor:
                seller = re.sub(r"^vendido (?:e entregue )?por:?\s*", "", vendor, flags=re.I)
                official = seller.lower() in ("magalu", "magazine luiza")
        else:  # Mercado Livre: a loja oficial de uma marca não é o próprio marketplace.
            link = card.select_one("a.poly-component__title[href], a.ui-search-link[href]")
            if not link:
                return None
            name, href = text(card.select_one("h2")) or text(link), link["href"]
            ident = re.search(r"MLB-?(\d+)", href)
            if not ident:
                return None
            code = "MLB" + ident[1]
            seller = text(card.select_one(".poly-component__seller, .ui-search-official-store-label")) or seller
            price = card.select_one(".poly-price__current, .ui-search-price__second-line")
            if not price:
                return None
            whole = text(price.select_one(".andes-money-amount__fraction")).replace(".", "")
            cents = text(price.select_one(".andes-money-amount__cents")) or "00"
            pix = amount(f"{whole}.{cents}")

        url = urljoin(self.base, href).split("#")[0]
        if not name or not pix or urlsplit(url).scheme != "https":
            return None
        code = code or urlsplit(url).path.strip("/")
        if not code:
            return None
        return Offer(
            store=self.key, code=code, name=name, url=url, seller=seller, official=official,
            price_avista=pix, price_parcelado=regular or pix, so_pix=not regular,
            available=not re.search(r"esgotad|indisponível|fora de estoque|avise-me|sem estoque", text(card), re.I),
            openbox=bool(re.search(r"open[ -]?box|recondicionado|usado\b|vitrine\b", name, re.I)),
        )
