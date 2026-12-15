import unittest
from unittest.mock import Mock, patch

from garimpo.__main__ import main
from garimpo.models import Product
from garimpo.stores import get_store
from garimpo import descoberta as d


class P32(unittest.TestCase):
    @patch("requests.get")
    def test_tabela(self, get):
        row = """<tr><td>RTX 5060 Ti 16GB</td><td>pichau</td><td>670584</td>
        <td><a href="https://www.pichau.com.br/gpu-x"><span data-valor-real="R$ 5.699,99">R$ 5.699,99</span></a></td></tr>"""
        get.return_value.text = '<table data-slot="table"><tbody>' + row*2 + row.replace(
            'gpu-x','gpu-y').replace('16GB','8GB') + row.replace('pichau.com.br','evil.org') + '</tbody></table>'
        filtro = Product("x", "x", [], gpu="RTX 5060 Ti", vram_gb=16)
        lote, _ = d.consultar("Hardware Barato", "hardwarebarato", "rtx-5060-ti-16gb", {}, filtro)
        self.assertEqual([(c.loja,c.preco) for c in lote], [("pichau",5699.99)])
        get.return_value.text = '<table><tr><td>Histórico de preços</td></tr></table>'
        with self.assertRaises(ValueError):
            d.hardwarebarato("rtx-5060-ti-16gb", {})
        with self.assertRaises(ValueError):
            d.hardwarebarato("../loja", {})
        self.assertEqual(get.call_count, 2)

    def test_urls(self):
        p = Product("x", "x", [], urls=["https://www.amazon.com.br/ssd/dp/B0DBR3DZWG?ref=x",
                                        "https://www.waz.com.br/ssd-123/p"])
        self.assertEqual(p.codigos, {"amazon":["B0DBR3DZWG"], "waz":["ssd-123"]})
        for url in ["https://www.amazon.com.br.evil.org/dp/B0DBR3DZWG", "https://www.waz.com.br/../p"]:
            with self.assertRaises(ValueError):
                Product("x", "x", [], urls=[url])

    def test_amazon(self):
        sess = Mock()
        resp = sess.get.return_value
        resp.status_code = 200
        resp.text = """<input id="ASIN" value="B0DBR3DZWG"><h1 id="productTitle">SSD</h1>
        <div id="availability">Em estoque</div><div id="corePriceDisplay_desktop_feature_div">
        <span class="priceToPay"><span class="a-price-whole">1.997,</span><span class="a-price-fraction">40</span></span></div>
        <div>12x R$ 166,45</div>"""
        fetch = get_store("amazon").fetch_product
        item, = fetch(sess, "B0DBR3DZWG")
        self.assertTrue(item.so_pix)
        self.assertEqual(item.price_avista, 1997.40)
        with self.assertRaises(ValueError):
            fetch(sess, "B0DBR3DZWA")
        resp.text = resp.text.replace("Em estoque", "Indisponível")
        self.assertEqual(fetch(sess, "B0DBR3DZWG"), [])

    def test_waz_nao_aceita_busca_generica(self):
        sess = Mock()
        sess.get.return_value.status_code = 200
        sess.get.return_value.json.return_value = [{"link":"https://www.waz.com.br/outro/p"}]
        with self.assertRaises(ValueError):
            get_store("waz").fetch_product(sess, "ssd-123")

    @patch("requests.get")
    def test_cobertura(self, get):
        get.return_value.text = '<script id="__NEXT_DATA__">{"props":{"pageProps":{"serverOffers":{"offers":[{"storeDomain":"pichau.com.br","offerStatusName":"FINISHED"}]}}}}</script>'
        with patch("builtins.print") as saida:
            main(["garimpo", "cobertura", "ssd", "mouse"])
        self.assertIn("encerradas=1", str(saida.call_args_list))
        self.assertIn("erro", str(saida.call_args_list))
        self.assertEqual(get.call_count, len(d.PROMOBIT)+2)
    def test_termo_sem_acessorio(self):
        self.assertFalse(d.corresponde("mouse", "Mousepad Gamer"))
        self.assertTrue(d.corresponde("mouse", "Mouse Gamer"))
        self.assertTrue(d.corresponde("rtx 5060 ti", "NVIDIA RTX5060Ti 16GB"))
        self.assertTrue(d.corresponde("memoria", "Memória DDR5"))
        self.assertFalse(d.corresponde("rtx 5060", "RTX 50600"))
