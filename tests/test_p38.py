import unittest
from unittest.mock import Mock

from garimpo.__main__ import Garimpo
from garimpo.models import Product
from garimpo.stores import get_store
from garimpo.stores.catalogo import ErroCatalogo


PAGINA = """<div id="productTitle">Ryzen 7 5700X3D</div>
<div id="corePriceDisplay_desktop_feature_div"><span class="priceToPay">
<span class="a-offscreen">R$ 2.473,61</span></span></div>
<div id="installmentCalculatorCentral_feature_div"><span>12x de R$ 217,02 sem juros</span>
<span class="highlight-total-line-desktop">(total parcelado R$ 2.603,80)</span></div>
<form id="addToCart"><input id="ASIN" name="ASIN" value="B0HPQDWN8D">
<input name="offerListingID" value="oferta"><input name="merchantID" value="loja">
<div id="availabilityInsideBuyBox_feature_div">
<div id="availability">Estimativa de envio de 6 a 7 dias</div>Os tributos de importação estão incluídos.</div>
<div id="merchantInfoFeature_feature_div">Enviado / Vendido
<span class="offer-display-feature-text-message">GX Group</span></div>
<span><input id="add-to-cart-button" type="submit" name="submit.add-to-cart"></span></form>"""


class EnvioAmazon(unittest.TestCase):
    def ler(self, html=PAGINA):
        session = Mock()
        session.get.return_value = Mock(status_code=200, text=html)
        return get_store('amazon').fetch_product(session, 'B0HPQDWN8D')

    def test_campos_da_oferta_habilitados_no_mesmo_formulario(self):
        for campo in ('ASIN', 'merchantID', 'offerListingID'):
            nome = f'name="{campo}"'
            for atributo in ('disabled', 'form="outro"'):
                with self.subTest(campo=campo, atributo=atributo), self.assertRaises(ErroCatalogo):
                    self.ler(PAGINA.replace(nome, f'{atributo} {nome}'))
        with self.assertRaises(ErroCatalogo):
            self.ler(PAGINA.replace('<input name="merchantID"', '<fieldset disabled><input name="merchantID"')
                     .replace('value="loja">', 'value="loja"></fieldset>'))

    def test_alerta_com_prazo(self):
        oferta, = self.ler()
        self.assertEqual((oferta.seller, oferta.price_avista, oferta.price_parcelado),
                         ('GX Group', 2473.61, 2603.80))
        g = Garimpo('config.example.yaml', ':memory:')
        self.addCleanup(g.db.conn.close)
        self.addCleanup(g.session.close)
        p = Product('cpu', 'Ryzen', ['5700X3D'], alvo_parcelado=2700)
        msg = g._mensagem(p, oferta, 'alvo', False, p.manual_limits)
        self.assertIn('Envio estimado de 6 a 7 dias', msg)
        self.assertIn('importação', msg)
        self.assertNotIn('Em estoque', msg)

    def test_recusa_sinais_insuficientes(self):
        for original, troca in [
            ('type="submit"', 'disabled type="submit"'),
            ('<span><input', '<span aria-disabled="true"><input'),
            ('<span><input', '<span style="display:none"><input'),
            ('<span><input', '</form><span><input'),
            ('type="submit"', 'form="outro" type="submit"'),
            ('GX Group', ''), ('value="loja"', 'value=""'), ('offerListingID', 'outro'),
            ('B0HPQDWN8D', 'B0HPQDWN8X'), ('6 a 7', '9 a 2'),
            ('priceToPay', 'preco-anterior'), ('2.473,61', '0,00'),
        ]:
            with self.subTest(troca=troca), self.assertRaises(ErroCatalogo):
                self.ler(PAGINA.replace(original, troca))

    def test_indisponivel_e_pronta_entrega(self):
        self.assertEqual(self.ler(PAGINA.replace('Estimativa de envio de 6 a 7 dias', 'Esgotado')), [])
        item, = self.ler(PAGINA.replace('Estimativa de envio de 6 a 7 dias', 'Em estoque'))
        self.assertIsNone(item.envio_estimado)

    def test_nao_inventa_parcelamento_ou_importacao(self):
        html = PAGINA.replace('sem juros', 'com juros').replace('tributos', 'impostos')
        item, = self.ler(html)
        self.assertTrue(item.so_pix)
        self.assertFalse(item.importacao)
