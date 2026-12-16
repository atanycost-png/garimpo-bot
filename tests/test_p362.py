import unittest
from unittest.mock import Mock

from garimpo.stores import get_store
from garimpo.stores.catalogo import ErroCatalogo


class AmazonProduto(unittest.TestCase):
    def oferta(self, vendedor='INTERCOMP', taxa='sem juros', total='429,00', estoque='Em estoque', extra=''):
        html = f"""<input id="ASIN" value="B0H7798SCP"><div id="productTitle">Cooler</div>
        <div id="availability">{estoque}</div>
        <div id="corePrice_feature_div"><span class="priceToPay"><span class="a-offscreen">R$ 407,55</span></span></div>
        <div id="shipFrom">Enviado por Amazon.com.br</div>
        <div id="merchantInfoFeature_feature_div">Vendido por
        <span class="offer-display-feature-text-message">{vendedor}</span></div>
        <div id="installmentCalculatorCentral_feature_div"><span>Em até</span>
        <span>8x de R$ 53,66 {taxa}</span>
        <span class="highlight-total-line-desktop">(total parcelado R$ {total})</span>
        <div>12x de R$ 38,00 sem juros (total parcelado R$ 456,00)</div></div>{extra}"""
        session = Mock()
        session.get.return_value = Mock(status_code=200, text=html)
        return get_store('amazon').fetch_product(session, 'B0H7798SCP')

    def test_total_explicito_nao_multiplica_parcela(self):
        o, = self.oferta()
        self.assertEqual((o.price_avista, o.price_parcelado, o.so_pix), (407.55, 429, False))
        self.assertEqual((o.seller, o.official), ('INTERCOMP', False))

    def test_envio_estimado_nao_confirma_estoque(self):
        with self.assertRaisesRegex(ErroCatalogo, 'envio estimado'):
            self.oferta(estoque='Estimativa de envio de 6 a 7 dias')

    def test_oficial_e_ambiguo(self):
        o, = self.oferta(vendedor='Amazon.com.br')
        self.assertEqual((o.seller, o.official), ('Amazon.com.br', True))
        o, = self.oferta(vendedor='Amazon.com.br', extra='<div id="merchantInfoFeature_feature_div">Outra</div>')
        self.assertEqual((o.seller, o.official), ('Vendedor não informado', False))

    def test_sem_total_seguro(self):
        for dados in [dict(taxa='com juros'), dict(total='42,90'), dict(total='429,001'), dict(total='')]:
            with self.subTest(dados=dados):
                o, = self.oferta(**dados)
                self.assertTrue(o.so_pix)

    def test_nao_inferir_estoque(self):
        with self.assertRaises(ErroCatalogo):
            self.oferta(estoque='Estimativa de envio de 6 a 7 dias')
        self.assertEqual(self.oferta(estoque='Indisponível'), [])
