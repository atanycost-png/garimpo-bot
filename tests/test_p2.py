import unittest
from unittest.mock import Mock, patch

from garimpo.__main__ import Garimpo
from garimpo.models import Offer, Product
from garimpo.stores import get_store


def oferta(nome):
    return Offer("amazon", "1", nome, "https://example.org", "Parceiro", False,
                 5899.99, 5899.99, True, so_pix=True)


class P2(unittest.TestCase):
    def setUp(self):
        self.g = Garimpo("config.example.yaml", ":memory:")
        self.addCleanup(self.g.session.close)
        self.addCleanup(self.g.db.conn.close)
        self.tg = Mock()
        self.g.tg = self.tg
        self.g.geral = {}

    def test_gpu(self):
        p = Product("gpu", "RTX", [], gpu="RTX 5060 Ti", vram_gb=16)
        for title in ("RTX5060TI 16GB", "GeForce RTX 5060 Ti OC 16 GB GDDR7", "RTX 5060 Ti 16G"):
            self.assertTrue(p.matches(oferta(title)), title)
        for title in ("RTX 5060 Ti 8GB + 16GB RAM", "RTX 5060 Ti 16 GB RAM", "RTX 5060 Ti",
                      "RTX 5060 Ti SUPER 16GB", "RTX 5060 16GB", "RTX 5060 Ti / RTX 5070 16GB",
                      "Notebook RTX 5060 Ti 16GB", "Kit RTX 5060 Ti 16GB", "RTX 5060 Ti 8G/16G"):
            self.assertFalse(p.matches(oferta(title)), title)
        self.assertTrue(Product("rx", "AMD", [], gpu="RX 9060 XT", vram_gb=16).matches(
            oferta("Radeon RX9060XT 16GB")))
        with self.assertRaises(ValueError):
            Product("err", "x", [], vram_gb=16)
    def test_menores_independentes(self):
        self.g.produtos = [Product("gpu", "GPU", [])]
        cartao = Offer("kabum", "2", "GPU", "https://example.org", "A&B", True, 6269.05, 6599, True)
        with patch.object(self.g, "coletar", return_value=[oferta("GPU"), cartao]):
            with self.assertLogs("garimpo", "INFO") as logs:
                self.g.rodada()
        self.g.enviar_resumo()
        for msg in (logs.output[0], self.tg.send.call_args.args[0]):
            self.assertIn("5.899,99 à vista (amazon", msg)
            self.assertIn("6.599,00 parcelado (kabum", msg)
        self.assertIn("A&amp;B", self.tg.send.call_args.args[0])
    @patch("garimpo.__main__.time.sleep")
    def test_urls(self, sleep):
        p = Product("disco", "SSD", [], urls=["https://www.kabum.com.br/produto/123/ssd?ref=x",
                                              "https://powertecgaming.com.br/ssd-adata?utm=1"],
                    codigos={"kabum": [123]})
        kabum = '<script id="__NEXT_DATA__">{"props":{"pageProps":{"product":{"id":123,"title":"SSD","available":true,"prices":{"price":500}}}}}</script>'
        power = """<h1>SSD Adata</h1>
            <script type="application/ld+json">{"@graph":[{"@type":"Product","offers":{"availability":"https://schema.org/InStock"}}]}</script>
            <div data-mage2-installments-product-id="100" data-mage2-installments-price="681.18"
             data-mage2-installments-is-pdp="1" data-mage2-installments-config='{"discounts":[{"title":"Pix","percentage":15}],"interestRates":[]}'></div>"""
        with patch.object(self.g.session, "get", side_effect=[Mock(text=kabum), Mock(text=power, status_code=200)]) as get:
            itens = self.g.coletar(p)
            self.assertEqual([x.args[0] for x in get.call_args_list],
                             ["https://www.kabum.com.br/produto/123", "https://powertecgaming.com.br/ssd-adata"])
        self.assertEqual([(o.store, o.code, o.price_avista) for o in itens],
                         [("kabum", "123", 500), ("powertec", "100", 579)])
        for url in ["http://localhost/", "https://***@evil.com/ssd",
                    "https://www.kabum.com.br/busca/ssd", "https://powertecgaming.com.br/../x"]:
            with self.assertRaises(ValueError):
                Product("x", "x", [], urls=[url])
    def test_diagnostico_amazon(self):
        cases = [
            ("<title>Robot Check</title>", "bloqueado", "verificação"),
            ('<div data-component-type="s-search-result" data-asin="B012345678"><h2>GPU</h2></div>',
             "erro", "sem preço"),
            ("<html>conteúdo inesperado</html>", "erro", "sem cards"),
        ]
        for html, estado, motivo in cases:
            with self.subTest(html=html):
                self.g.pausada_ate.clear()
                p = Product("teste", "Teste", [], buscas={"amazon": ["GPU"]})
                with patch.object(self.g.session, "get", return_value=Mock(text=html, status_code=200)):
                    self.g.coletar(p)
                row, = self.g.db.saude()
                self.assertEqual(row["estado"], estado)
                self.assertIn(motivo, row["motivo"])
                self.assertIn("HTTP 200", row["motivo"])
                self.assertNotIn("amazon", self.g.lojas_ok)

    def test_vazio_amazon(self):
        session = Mock()
        session.get.return_value.text = "<h2>Nenhum resultado para produto</h2>"
        self.assertEqual(get_store("amazon").fetch(session, "produto"), [])
    def test_kabum_url_sem_cartao_ou_produto_errado(self):
        import json
        session = Mock()
        product = {"id": 10, "title": "SSD", "available": True, "prices": {"priceWithDiscount": 100}}
        data = {"props": {"pageProps": {"product": product}}}
        session.get.return_value.text = f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>'
        store = get_store("kabum")
        item, = store.fetch_product(session, 10)
        self.assertTrue(item.so_pix)
        with self.assertRaises(ValueError):
            store.fetch_product(session, 11)
    def test_busca_kabum_sem_cartao(self):
        import json
        from garimpo.stores.kabum import parse_search_html
        card = {"code": 10, "priceWithDiscount": 90, "available": True}
        data = {"props": {"pageProps": {"data": {"catalogServer": {"data": [card]}}}}}
        items, _ = parse_search_html(f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>')
        self.assertTrue(items[0].so_pix)
