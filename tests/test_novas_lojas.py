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

    def test_powertec_pix_dinamico(self):
        oferta, = self.buscar("powertec", """
            <form class="product-item"><a class="product-item-link" href="/ssd">SSD</a>
            <div data-mage2-installments-product-id="100" data-mage2-installments-price="681.18"
             data-mage2-installments-config='{"discounts":[{"title":"Pix","percentage":15}],"interestRates":[]}'></div></form>""")
        self.assertEqual((oferta.code, oferta.price_avista, oferta.price_parcelado), ("100", 579.0, 681.18))
        self.assertTrue(oferta.official)

    def test_amazon(self):
        oferta, = self.buscar("amazon", """
            <div data-component-type="s-search-result" data-asin="B012345678"><h2>SSD</h2>
            <span class="a-price a-text-price"><span class="a-offscreen">R$ 999,99</span></span>
            <span class="a-price"><span class="a-offscreen">R$ 809,10</span></span></div>""")
        self.assertFalse(oferta.official)
        self.assertEqual(oferta.price_avista, 809.1)
        self.assertTrue(oferta.so_pix)

    def test_bloqueio_nao_e_estoque_vazio(self):
        for loja in "pichau powertec amazon".split():
            with self.subTest(loja=loja), self.assertRaisesRegex(ValueError, "bloqueada"):
                self.buscar(loja, "<title>Verificação</title>")