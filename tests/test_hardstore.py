import unittest
from unittest.mock import Mock

from garimpo.stores import get_store
from garimpo.models import Limits, faixas
from garimpo.stores.catalogo import FalhaPagina


CARD = """<div class="products-list__item"><div class="product-card">
<h3 class="product-card__name"><a href="/shop/products/rtx">RTX 5060 Ti 16GB</a></h3>
<div class="product-card__rating-legend">Reviews | ID: 31497</div>
<div class="product-card__availability">Status: <span>Em Estoque</span></div>
<span class="oferta-precos__por"><span class="oferta-precos__valor">R$ 5.989,00</span>
<small>à vista</small></span><span>12x de R$ 587,16 sem juros</span></div></div>"""


class HardstoreTest(unittest.TestCase):
    def setUp(self):
        self.loja = get_store('hardstore')
        self.assertIsNotNone(self.loja)
        self.s = Mock()

    def buscar(self, *html):
        self.s.get.side_effect = [Mock(status_code=200, text=x) for x in html]
        return self.loja.fetch(self.s, 'rtx', delay=0)

    def test_preco(self):
        o, = self.buscar(CARD + CARD)
        self.assertEqual((o.code, o.price_avista, o.url), ('31497', 5989, 'https://hardstore.com.br/shop/products/rtx'))
        self.assertEqual(faixas(o, Limits(teto_parcelado=7000)), {})

    def test_esgotado_e_vazio(self):
        self.assertEqual(self.buscar(CARD.replace('Em Estoque', 'Esgotado')), [])
        self.assertEqual(self.buscar('<div class="products-view__empty-title">Nenhum item encontrado com esta pesquisa</div>'), [])

    def test_encomenda_nao_e_estoque(self):
        self.assertEqual(self.buscar(CARD.replace('Em Estoque', 'Encomenda')), [])

    def test_falhas(self):
        for html in ('login', CARD.replace('Em Estoque', 'Prazo incerto'), CARD.replace('/shop/', '//outro/shop/'),
                     CARD.replace('à vista', 'parcela'), CARD.replace('5.989,00', '0,00')):
            with self.subTest(html=html), self.assertRaises(FalhaPagina):
                self.buscar(html)

    def test_pagina_parcial(self):
        with self.assertRaises(FalhaPagina) as falha:
            self.buscar(CARD + '<a href="/shop/catalog?filter_search=rtx&amp;page=2">2</a>', 'login')
        self.assertEqual(len(falha.exception.ofertas), 1)
