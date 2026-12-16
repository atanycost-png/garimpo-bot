"""Buscas em catálogos HTML. Nunca usar o valor de uma parcela como preço total."""
import json
import re
import time
from decimal import Decimal, ROUND_HALF_UP
from urllib.parse import quote_plus, urljoin, urlsplit

from requests import RequestException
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
    widget = card if card.has_attr("data-mage2-installments-price") else card.select_one("[data-mage2-installments-price]")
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


class ErroCatalogo(ValueError):
    """Diagnóstico seguro para persistência: nunca inclui HTML, cookies ou URL."""


class FalhaPagina(ErroCatalogo):
    """Uma falha não invalida as ofertas já lidas nem confirma ausências."""

    def __init__(self, pagina, erro, ofertas):
        self.response = getattr(erro, "response", None)
        detalhe = str(erro) if isinstance(erro, ErroCatalogo) else type(erro).__name__
        if self.response is not None:
            detalhe = f"HTTP {self.response.status_code}"
        super().__init__(f"página {pagina}: {detalhe}")
        self.ofertas = ofertas


class Catalogo:
    def __init__(self, key, label, host, path, cards):
        self.key = key
        self.label = label
        self.base = "https://" + host
        self.path = path
        self.cards = cards

    def search_url(self, term):
        query = quote_plus(term.strip())
        return self.base + self.path.format(q=query)

    def fetch(self, session, term, max_pages=2, delay=2.0):
        offers = {}
        url = self.search_url(term)
        for page in range(1, max_pages + 1):
            if page > 1:
                time.sleep(delay)
            try:
                items, soup = self._ler_pagina(session, url)
            except (ErroCatalogo, RequestException) as exc:
                raise FalhaPagina(page, exc, list(offers.values())) from None
            if soup is None:
                break
            before = len(offers)
            offers.update((o.code, o) for o in items)
            if items and len(offers) == before:
                break
            url = self._proxima(soup, url, term, page)
            if not url:
                break
        return list(offers.values())

    def _proxima(self, soup, url, term, page):
        link = soup.select_one('a[rel~=next], a.next, a.s-pagination-next, '
                               'a[aria-label*="próxima" i], .andes-pagination__button--next a, '
                               'a[data-testid="pagination-next"]')
        if not link or not link.get("href"):
            return None
        url = urljoin(url, str(link["href"]))
        if urlsplit(url)[:2] != urlsplit(self.base)[:2]:
            return None
        return url

    def _ler_pagina(self, session, url):
        response = session.get(url, timeout=30)
        response.raise_for_status()
        soup = BeautifulSoup(response.text, "html.parser")
        cards = soup.select(self.cards)
        if self.key == "amazon":
            status = getattr(response, "status_code", 200)
            if (re.search(r"robot check|verificação|captcha|just a moment", text(soup.title), re.I)
                    or soup.select_one('form[action*="validateCaptcha"], #captchacharacters')):
                raise ErroCatalogo(f"Amazon: página bloqueada por verificação (HTTP {status})")
        if not cards and re.search(r"nenhum resultado|não encontramos resultados|"
                                   r"não retornou resultados|não há anúncios|nenhum produto encontrado",
                                   text(soup), re.I):
            return [], None
        items = [o for card in cards if (o := self.parse_card(card))]
        # A Powertec troca o formulário por uma div sem preço quando esgota.
        sold_out = self.key == "powertec" and cards and all(
            "fora de estoque" in text(card).lower() for card in cards
        )
        if not items and not sold_out:
            if self.key == "amazon":
                detalhe = f"{len(cards)} cards sem preço ou identificação válida" if cards else "sem cards reconhecidos"
                raise ErroCatalogo(f"Amazon: {detalhe} (HTTP {status})")
            raise ErroCatalogo(f"{self.label}: página bloqueada ou layout mudou")
        return items, soup

    def parse_card(self, card):
        official = self.key == "powertec"
        seller = self.label if official else "Vendedor não informado"
        regular = None
        if official:
            link = card.select_one("a.product-item-link[href], .product-name a[href]")
            if not link:
                return None
            name, href = text(link), link["href"]
            ident = card.select_one("[data-mage2-installments-product-id]")
            code = ident["data-mage2-installments-product-id"] if ident else card.get("data-sku")
            pix, regular = magento_prices(card)
        else:  # Amazon
            code = card.get("data-asin", "")
            if not re.fullmatch(r"[A-Z0-9]{10}", code):
                return None
            href, name = f"/dp/{code}", text(card.select_one("h2"))
            pix = money(card.select_one(".a-price:not(.a-text-price) .a-offscreen"))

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

class Powertec(Catalogo):
    def fetch_product(self, session, code):
        if not re.fullmatch(r"[a-zA-Z0-9_-]+(?:\.html)?", str(code)):
            raise ValueError("Powertec: identificador inválido")
        url = f"{self.base}/{code}"
        response = session.get(url, timeout=30, allow_redirects=False)
        response.raise_for_status()
        if response.status_code != 200:
            raise ValueError("Powertec: produto redirecionado ou indisponível")
        soup = BeautifulSoup(response.text, "html.parser")
        name = text(soup.select_one("h1"))
        # Só considerar o produto principal, nunca os cards de recomendação.
        stock = None
        for script in soup.select('script[type="application/ld+json"]'):
            data = json.loads(script.get_text())
            nodes = data if isinstance(data, list) else data.get("@graph", [data])
            for node in nodes:
                if node.get("@type") == "Product":
                    stock = node.get("offers", {}).get("availability", "").split("/")[-1]
                    break
            if stock:
                break
        if stock in ("OutOfStock", "Discontinued", "SoldOut"):
            return []
        widget = soup.select_one('[data-mage2-installments-is-pdp="1"]')
        if not name or stock != "InStock" or not widget or not widget.get("data-mage2-installments-product-id"):
            raise ValueError("Powertec: não foi possível confirmar produto e estoque")
        pix, regular = magento_prices(widget)
        if not pix:
            raise ValueError("Powertec: preço do produto ausente")
        return [Offer(self.key, str(widget["data-mage2-installments-product-id"]), name, url,
                      self.label, True, pix, regular or pix, True, so_pix=not regular,
                      openbox=bool(re.search(r"open[ -]?box|recondicionado|usado\b|vitrine\b", name, re.I)))]

def _vendedor_amazon(soup):
    blocos = soup.select('#merchantInfoFeature_feature_div')
    if len(blocos) == 1 and re.match(r'^(?:Vendido por|Enviado\s*/\s*Vendido)\b', text(blocos[0]), re.I):
        nomes = {text(x) for x in blocos[0].select('.offer-display-feature-text-message, #sellerProfileTriggerId') if text(x)}
        if len(nomes) == 1:
            nome = nomes.pop()
            oficial = nome.casefold() == 'amazon.com.br' and not blocos[0].select_one('#sellerProfileTriggerId')
            return nome, oficial
    return 'Vendedor não informado', False


def _cartao_amazon(soup, avista):
    # Somente o resumo principal; tabelas de outros meios de pagamento não valem.
    blocos = soup.select('#installmentCalculatorCentral_feature_div')
    if len(blocos) != 1:
        return None
    totais = blocos[0].select(':scope > .highlight-total-line-desktop')
    if len(totais) != 1:
        return None
    linha = text(totais[0].find_previous_sibling())
    moeda = r'((?:[0-9]{1,3}(?:\.[0-9]{3})+|[0-9]+),[0-9]{2})'
    plano = re.fullmatch(r'([2-9]|[1-9][0-9])x de R\$\s*' + moeda + r' sem juros', linha, re.I)
    resumo = re.fullmatch(r'\(total parcelado R\$\s*' + moeda + r'\)', text(totais[0]), re.I)
    if not plano or not resumo:
        return None
    total = Decimal(resumo[1].replace('.', '').replace(',', '.'))
    parcela = Decimal(plano[2].replace('.', '').replace(',', '.'))
    # O arredondamento da parcela pode variar. Nunca usar o produto como preço.
    if total < Decimal(str(avista)) or abs(total - parcela * int(plano[1])) > Decimal('1.00'):
        return None
    return float(total)


def _prazo_amazon(soup, asin, stock):
    prazo = re.fullmatch(r'estimativa de envio (de ([1-9][0-9]?) a ([1-9][0-9]?) dias)', stock)
    if not prazo or int(prazo[2]) > int(prazo[3]):
        return None
    forms = soup.select('form#addToCart')
    if len(forms) != 1 or len(soup.select('#availability')) != 1:
        return None
    form = forms[0]
    if (len(soup.select('input#ASIN')) != 1 or form.select_one('input[name="ASIN"]') is not asin
            or len(form.select('input[name="ASIN"]')) != 1 or not form.select_one('#availability')
            or _vendedor_amazon(form)[0] == 'Vendedor não informado'
            or _vendedor_amazon(form) != _vendedor_amazon(soup)):
        return None
    for campo in ('ASIN', 'offerListingID', 'merchantID'):
        entradas = form.select(f'input[name="{campo}"]')
        if len(entradas) != 1:
            return None
        entrada = entradas[0]
        if (entrada.has_attr('disabled') or entrada.find_parent('fieldset', disabled=True)
                or entrada.get('form', 'addToCart') != 'addToCart'
                or not entrada.get('value', '').strip()):
            return None
    for ident, nome in [('add-to-cart-button', 'submit.add-to-cart'), ('buy-now-button', 'submit.buy-now')]:
        botoes = form.select(f'input#{ident}[type="submit"][name="{nome}"]')
        if len(botoes) != 1 or botoes[0].get('form', 'addToCart') != 'addToCart':
            continue
        for tag in (botoes[0], *botoes[0].parents):
            classes = set(tag.get('class', []))
            if (tag.has_attr('disabled') or tag.has_attr('hidden') or tag.has_attr('inert')
                    or any(tag.get(k, '').lower() == 'true' for k in ('aria-disabled', 'aria-hidden'))
                    or classes.intersection({'a-button-disabled', 'aok-hidden', 'a-hidden', 'a-disabled'})
                    or re.search(r'display\s*:\s*none|visibility\s*:\s*hidden', tag.get('style', ''), re.I)):
                break
        else:
            return prazo[1]
    return None


class Amazon(Catalogo):
    def fetch_product(self, session, code):
        if not re.fullmatch(r"[A-Z0-9]{10}", str(code)):
            raise ErroCatalogo("Amazon: ASIN inválido")
        url = f"{self.base}/dp/{code}"
        resp = session.get(url, timeout=30, allow_redirects=False)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, "html.parser")
        asin = soup.select_one("input#ASIN")
        name = text(soup.select_one("#productTitle"))
        if resp.status_code != 200 or not name or not asin or asin.get("value") != code:
            raise ErroCatalogo("Amazon: produto não confirmado ou página bloqueada")
        stock = text(soup.select_one("#availability")).lower()
        if re.search(r"indisponível|fora de estoque|esgotado", stock):
            return []
        prices = soup.select("#corePriceDisplay_desktop_feature_div .priceToPay, "
                             "#corePrice_feature_div .priceToPay")
        prazo = None
        if stock.startswith("estimativa de envio"):
            prazo = _prazo_amazon(soup, asin, stock)
            if not prazo:
                raise ErroCatalogo("Amazon: envio estimado, compra não confirmada")
        elif not re.search(r"\bem estoque\b", stock):
            raise ErroCatalogo("Amazon: estoque não confirmado")
        if not prices or (prazo and len(prices) != 1):
            raise ErroCatalogo("Amazon: preço principal ausente ou ambíguo")
        price = prices[0]
        aviso = text(soup.select_one('form#addToCart #availabilityInsideBuyBox_feature_div')).casefold()
        inteiro = price.select_one(".a-price-whole")
        fracao = price.select_one(".a-price-fraction")
        total = money(price.select_one(".a-offscreen"))
        if not total and inteiro and fracao:
            base = inteiro.get_text(strip=True).rstrip(",").replace(".", "")
            if base.isdigit() and re.fullmatch(r"[0-9]{2}", text(fracao)):
                total = float(f"{base}.{text(fracao)}")
        if not total or total <= 0:
            raise ErroCatalogo("Amazon: valor total ausente")
        vendedor, oficial = _vendedor_amazon(soup)
        cartao = _cartao_amazon(soup, total)
        return [Offer(self.key, code, name, url, vendedor, oficial,
                      total, cartao or total, True, so_pix=cartao is None,
                      envio_estimado=prazo, importacao='tributos de importação estão incluídos' in aviso,
                      openbox=bool(re.search(r"open[ -]?box|recondicionado|usado\b|vitrine", name, re.I)))]