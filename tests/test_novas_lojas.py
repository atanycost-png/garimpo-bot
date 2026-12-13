import unittest
from types import SimpleNamespace
from unittest.mock import Mock

from garimpo.models import Limits, level
from garimpo.stores import get_store


class NovasLojas(unittest.TestCase):
    def buscar(self, loja, html):
        store = get_store(loja)
        self.assertIsNotNone(store)
        session = Mock()
        session.get.return_value = SimpleNamespace(text=html, raise_for_status=lambda: None)
        return store.fetch(session, "ssd nvme", max_pages=1)

    def test_pichau_sem_cartao(self):
        import json
        product = {"id": 42, "name": "SSD", "url_key": "ssd", "stock_status": "IN_STOCK",
                   "pichau_prices": {"avista": 299.99}}
        flight = json.dumps("1:" + json.dumps(product))
        oferta, = self.buscar("pichau", f"self.__next_f.push([1,{flight}])")
        self.assertIsNone(level(oferta, Limits(alvo_parcelado=300)))

    def test_pichau_bloqueio_com_next(self):
        with self.assertRaisesRegex(ValueError, "bloqueada"):
            self.buscar("pichau", 'self.__next_f.push([1,"1:[]"])')

    def test_powertec_esgotados_nao_impedem_paginacao(self):
        session = Mock()
        def page(html):
            return SimpleNamespace(text=html, raise_for_status=lambda: None)

        empty = page('<div class="product-item">Fora de estoque. Avise-me quando chegar</div>'
                     '<a aria-label="Próxima página" href="/pagina2">2</a>')
        available = page('<form class="product-item"><a href="/ssd" class="product-item-link">SSD</a>'
                         '<span data-mage2-installments-price="123.00"></span></form>')
        session.get.side_effect = [empty, available]
        offers = get_store("powertec").fetch(session, "ssd", max_pages=2, delay=0)
        self.assertEqual([o.name for o in offers], ["SSD"])

    def test_mercadolivre_verificacao(self):
        session = Mock()
        session.get.return_value = SimpleNamespace(
            url="https://www.mercadolivre.com.br/gz/account-verification?go=abc",
            text="<title>Mercado Libre</title>", raise_for_status=lambda: None)
        with self.assertRaisesRegex(ValueError, "bloqueada.*verificação de conta"):
            get_store("mercadolivre").fetch(session, "ssd")

    def test_powertec_pix_dinamico(self):
        oferta, = self.buscar("powertec", """
            <form class="product-item"><a class="product-item-link" href="/ssd">SSD</a>
            <div data-mage2-installments-product-id="100" data-mage2-installments-price="681.18"
             data-mage2-installments-config='{"discounts":[{"title":"Pix","percentage":15}],"interestRates":[]}'></div></form>""")
        self.assertEqual((oferta.code, oferta.price_avista, oferta.price_parcelado), ("100", 579.0, 681.18))
        self.assertTrue(oferta.official)

    def test_gigantec(self):
        oferta, = self.buscar("gigantec", """
            <li class="product-item"><a class="product-item-link" href="/ssd.html">SSD</a>
            <span data-price-type="finalPrice" data-price-amount="1200.90"></span>
            <span class="price-boleto">R$ 1.080,81</span></li>""")
        self.assertEqual((oferta.price_avista, oferta.price_parcelado), (1080.81, 1200.90))

    def test_terabyte(self):
        oferta, = self.buscar("terabyte", """
            <div class="pbox"><a class="prod-name" href="/produto/123/ssd">SSD Open Box</a>
            <div class="prod-new-price">R$ 899,90</div></div>""")
        self.assertTrue(oferta.openbox)
        self.assertEqual(oferta.code, "123")
        self.assertIsNone(level(oferta, Limits(alvo_parcelado=900)))

    def test_amazon(self):
        oferta, = self.buscar("amazon", """
            <div data-component-type="s-search-result" data-asin="B012345678"><h2>SSD</h2>
            <span class="a-price a-text-price"><span class="a-offscreen">R$ 999,99</span></span>
            <span class="a-price"><span class="a-offscreen">R$ 809,10</span></span></div>""")
        self.assertFalse(oferta.official)
        self.assertEqual(oferta.price_avista, 809.1)
        self.assertTrue(oferta.so_pix)

    def test_magalu(self):
        oferta, = self.buscar("magalu", """
            <a data-testid="product-card-container" href="/ssd/p/ab123/in/ssd/">
            <h2 data-testid="product-title">SSD</h2><p data-testid="price-value">R$ 599,00</p>
            <span data-testid="seller-name">Vendido por Parceiro</span></a>""")
        self.assertEqual((oferta.seller, oferta.official, oferta.code), ("Parceiro", False, "ab123"))

    def test_mercadolivre(self):
        oferta, = self.buscar("mercadolivre", """
            <li class="ui-search-layout__item"><a class="poly-component__title"
            href="https://produto.mercadolivre.com.br/MLB-123456-ssd-_JM#item">SSD</a>
            <div class="poly-price__current"><span class="andes-money-amount__fraction">1.200</span>
            <span class="andes-money-amount__cents">99</span></div></li>""")
        self.assertEqual((oferta.code, oferta.price_avista), ("MLB123456", 1200.99))
        self.assertFalse(oferta.official)

    def test_bloqueio_nao_e_estoque_vazio(self):
        for loja in "pichau terabyte gigantec powertec amazon magalu mercadolivre".split():
            with self.subTest(loja=loja), self.assertRaisesRegex(ValueError, "bloqueada"):
                self.buscar(loja, "<title>Verificação</title>")
