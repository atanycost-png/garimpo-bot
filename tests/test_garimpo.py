"""Testes com dados reais da KaBuM capturados em 13/12/2026.

Rodar:  python -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from garimpo.db import DB  # noqa: E402
from garimpo.models import Limits, Offer, Product, level  # noqa: E402
from garimpo.stores import kabum  # noqa: E402

NOW = 1797182000  # 13/12/2026, dentro da oferta "12DO12"

ITENS = [
    # vendido pela KaBuM, sem oferta
    {"code": 730378, "name": "Placa de Vídeo ASUS DUAL RTX 5060 TI O16G NVIDIA GeForce, 16GB GDDR7, 2602MHz, 128 bits",
     "friendlyName": "placa-de-video-asus-dual-rtx-5060-ti-o16g", "sellerName": "KaBuM!", "sellerId": 0,
     "price": 6736.83, "priceWithDiscount": 6399.99, "available": True, "offer": None},
    # oferta relâmpago ativa (mais barata que o preço "normal")
    {"code": 1078256, "name": "Placa de Vídeo MSI GeForce RTX 5060 Ti Shadow 2X OC Plus NVIDIA GeForce, 16GB, GDDR7, 128-bits",
     "friendlyName": "placa-de-video-nvidia-msi-rtx-5060ti-16gb", "sellerName": "KaBuM!", "sellerId": 0,
     "price": 8478.4, "priceWithDiscount": 7630.56, "available": True,
     "offer": {"name": "12DO12", "price": 7777.77, "priceWithDiscount": 6999.99,
               "startsAt": 1797019860, "endsAt": 1797264000}},
    # oferta já encerrada -> deve ser ignorada
    {"code": 1, "name": "Placa de Vídeo Teste RTX 5060 Ti 16GB", "friendlyName": "teste",
     "sellerName": "KaBuM!", "sellerId": 0, "price": 7000, "priceWithDiscount": 6500, "available": True,
     "offer": {"name": "VELHA", "price": 5000, "priceWithDiscount": 4500, "startsAt": 1, "endsAt": 2}},
    # vendedor parceiro (marketplace)
    {"code": 1064793, "name": "Placa De Vídeo PCyes Nvidia Geforce RTX 5060 Ti, 16gb, Gddr7, Dlss, Ray Tracing",
     "friendlyName": "pcyes", "sellerName": "Cia PC", "sellerId": 6486,
     "price": 6618.5, "priceWithDiscount": 6618.5, "available": True, "offer": None},
    # PC montado -> filtro deve excluir
    {"code": 949622, "name": "PC Gamer Full Black Ryzen 7 5700x | RTX 5060 Ti 16gb | 32gb Ddr4",
     "friendlyName": "pc-gamer", "sellerName": "Infotech Campinas", "sellerId": 9345,
     "price": 13680, "priceWithDiscount": 12312, "available": True, "offer": None},
    # versão 8 GB -> filtro deve excluir
    {"code": 2, "name": "Placa de Vídeo MSI RTX 5060 Ti Ventus 2X OC 8GB GDDR7 128 bits",
     "friendlyName": "8gb", "sellerName": "KaBuM!", "sellerId": 0,
     "price": 4999.99, "priceWithDiscount": 4449, "available": True, "offer": None},
    # esgotado
    {"code": 3, "name": "Placa de Vídeo Zotac RTX 5060 Ti 16GB Twin Edge", "friendlyName": "zotac",
     "sellerName": "KaBuM!", "sellerId": 0, "price": 5000, "priceWithDiscount": 4800, "available": False,
     "offer": None},
]


def busca_html(itens, data_como_texto=False, total_paginas=1):
    data = {"catalogServer": {"data": itens, "pagination": {"current": 1, "total": total_paginas}}}
    if data_como_texto:
        data = json.dumps(data)
    nd = {"props": {"pageProps": {"data": data}}, "page": "/busca/[...slug]"}
    return f'<html><script id="__NEXT_DATA__" type="application/json">{json.dumps(nd)}</script></html>'


RTX = Product(
    key="rtx", nome="RTX 5060 Ti 16 GB",
    buscas={"kabum": ["rtx 5060 ti 16gb"]},
    incluir=[r"^placa de v[ií]deo", r"5060\s*ti", r"16\s*g"],
    excluir=[r"\b8\s*gb\b", "pc gamer"],
    vendedores="oficial",
    alvo_parcelado=5800, teto_parcelado=6800,
)


class TestKabumBusca(unittest.TestCase):
    def setUp(self):
        self.ofertas, self.paginas = kabum.parse_search_html(busca_html(ITENS), now=NOW)
        self.por_codigo = {o.code: o for o in self.ofertas}

    def test_precos_basicos(self):
        o = self.por_codigo["730378"]
        self.assertEqual(o.price_avista, 6399.99)
        self.assertEqual(o.price_parcelado, 6736.83)
        self.assertTrue(o.official)
        self.assertTrue(o.url.startswith("https://www.kabum.com.br/produto/730378/"))

    def test_oferta_ativa_usa_preco_da_oferta(self):
        o = self.por_codigo["1078256"]
        self.assertEqual((o.price_avista, o.price_parcelado), (6999.99, 7777.77))
        self.assertEqual(o.promo, "12DO12")

    def test_oferta_encerrada_e_ignorada(self):
        o = self.por_codigo["1"]
        self.assertEqual((o.price_avista, o.price_parcelado), (6500, 7000))
        self.assertIsNone(o.promo)

    def test_marketplace(self):
        self.assertFalse(self.por_codigo["1064793"].official)

    def test_data_como_texto_json(self):
        ofertas, _ = kabum.parse_search_html(busca_html(ITENS, data_como_texto=True), now=NOW)
        self.assertEqual(len(ofertas), len(ITENS))

    def test_busca_sem_lista(self):
        nd = {"props": {"pageProps": {"data": {"type": "search", "params": {}}}}}
        html = f'<script id="__NEXT_DATA__">{json.dumps(nd)}</script>'
        self.assertEqual(kabum.parse_search_html(html), ([], 1))

    def test_pagina_bloqueada(self):
        with self.assertRaises(ValueError):
            kabum.parse_search_html("<html>Access denied</html>")

    def test_filtros(self):
        aceitos = {o.code for o in self.ofertas if RTX.matches(o)}
        # entram: ASUS, MSI (oferta), Teste. Saem: marketplace, PC gamer, 8GB, esgotado
        self.assertEqual(aceitos, {"730378", "1078256", "1"})

    def test_filtro_marketplace_liberado(self):
        p = Product(**{**RTX.__dict__, "vendedores": "todos"})
        aceitos = {o.code for o in self.ofertas if p.matches(o)}
        self.assertIn("1064793", aceitos)
        self.assertNotIn("949622", aceitos)

    def test_vendedor_bloqueado(self):
        p = Product(**{**RTX.__dict__, "vendedores": "todos", "vendedores_bloqueados": ["cia pc"]})
        aceitos = {o.code for o in self.ofertas if p.matches(o)}
        self.assertNotIn("1064793", aceitos)

    def test_config_antigo_so_loja_oficial(self):
        p = Product(key="x", nome="x", incluir=[], so_loja_oficial=False)
        self.assertEqual(p.vendedores, "todos")


class TestKabumProduto(unittest.TestCase):
    def test_produto_com_oferta(self):
        nd = {"props": {"pageProps": {"product": {
            "id": 1053828,
            "title": "Processador AMD Ryzen 7 5800X3D, 3.4GHz (4.5GHz Max Turbo), Cache 100MB",
            "friendlyName": "processador-amd-ryzen-7-5800x3d",
            "price": 2705.87,
            "prices": {"oldPrice": 3411.75, "priceWithDiscount": 2299.99, "price": 2705.87},
            "sellerName": "KaBuM!", "sellerId": 0, "available": True,
            "offer": {"campaignName": "OFERTAS KABUM"}}}}}
        o = kabum.parse_product_html(f'<script id="__NEXT_DATA__">{json.dumps(nd)}</script>')
        self.assertEqual((o.price_avista, o.price_parcelado), (2299.99, 2705.87))
        self.assertEqual(o.promo, "OFERTAS KABUM")
        self.assertTrue(o.available and o.official)

    def test_produto_esgotado_sem_oferta(self):
        nd = {"props": {"pageProps": {"product": {
            "id": 636077, "title": "Air cooler Thermalright Peerless Assassin 120 Black",
            "friendlyName": "x", "price": 366.66,
            "prices": {"priceWithDiscount": 329.99, "price": 366.66},
            "sellerName": "KaBuM!", "sellerId": 0, "available": False, "offer": False}}}}
        o = kabum.parse_product_html(f'<script id="__NEXT_DATA__">{json.dumps(nd)}</script>')
        self.assertFalse(o.available)
        self.assertIsNone(o.promo)


def oferta(code="1", parcelado=6000.0, avista=5500.0):
    return Offer("kabum", code, "Placa de Vídeo X", "u", "KaBuM!", True, avista, parcelado, True)


class TestNiveis(unittest.TestCase):
    def test_niveis(self):
        lim = RTX.manual_limits
        self.assertEqual(level(oferta(parcelado=5700), lim), "alvo")
        self.assertEqual(level(oferta(parcelado=6500), lim), "teto")
        self.assertIsNone(level(oferta(parcelado=7000), lim))

    def test_alvo_avista(self):
        lim = Limits(alvo_avista=5000)
        self.assertEqual(level(oferta(parcelado=6000, avista=4900), lim), "alvo")


class TestDB(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = DB(os.path.join(self.tmp.name, "t.db"))

    def tearDown(self):
        self.db.conn.close()
        self.tmp.cleanup()

    def test_stats_usa_minimo_diario(self):
        dia = 86400
        hoje = time.time()
        # 4 dias; em cada dia duas ofertas, a estatística usa só a menor
        for i, minimo in enumerate([6000, 6200, 5800, 6400]):
            ts = hoje - (3 - i) * dia
            self.db.save("rtx", [oferta("a", minimo, minimo - 500), oferta("b", minimo + 900, minimo)], ts)
        s = self.db.stats("rtx", 30)
        self.assertEqual(s["dias_com_dados"], 4)
        self.assertEqual(s["parcelado"]["min"], 5800)
        self.assertEqual(s["parcelado"]["mediana"], 6100)
        self.assertLess(s["parcelado"]["p25"], s["parcelado"]["mediana"])

    def test_alertas(self):
        o = oferta()
        self.assertIsNone(self.db.last_alert("rtx", o, "alvo"))
        self.db.mark_alert("rtx", o, "alvo", 5700)
        self.assertEqual(self.db.last_alert("rtx", o, "alvo"), 5700)
        self.assertEqual(self.db.min_ever("rtx"), None)


if __name__ == "__main__":
    unittest.main()


class TestGarimpo(unittest.TestCase):
    """Limites automáticos, pausa por bloqueio e resumo."""

    def setUp(self):
        import garimpo.__main__ as G
        self.G = G
        self.tmp = tempfile.TemporaryDirectory()
        cfg = os.path.join(self.tmp.name, "c.yaml")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write(
                "geral: {auto_dias: 30, auto_min_dias: 3, resumo_diario: '00:00'}\n"
                "produtos:\n"
                "  rtx:\n"
                "    nome: RTX\n"
                "    incluir: []\n"
                "    alvo_parcelado: 5800\n"
                "    teto_parcelado: 6235\n"
            )
        self.g = G.Garimpo(cfg, os.path.join(self.tmp.name, "g.db"))
        self.enviadas = []
        self.g.tg.send = self.enviadas.append

    def tearDown(self):
        self.g.db.conn.close()
        self.tmp.cleanup()

    def _historico(self, minimos):
        for i, m in enumerate(minimos):
            ts = time.time() - (len(minimos) - 1 - i) * 86400
            self.g.db.save("rtx", [oferta("a", m, m - 500)], ts)

    def test_limites_manuais_sem_historico(self):
        self._historico([6000, 6100])  # só 2 dias < auto_min_dias
        lim = self.g.limits(self.g.produtos[0])
        self.assertEqual((lim.alvo_parcelado, lim.teto_parcelado, lim.origem), (5800, 6235, "manual"))

    def test_limites_automaticos(self):
        self._historico([6000, 6400, 5800, 6200])
        lim = self.g.limits(self.g.produtos[0])
        self.assertEqual(lim.teto_parcelado, 6100)          # mediana dos mínimos diários
        self.assertLess(lim.alvo_parcelado, lim.teto_parcelado)  # p25
        self.assertTrue(lim.origem.startswith("auto"))

    def test_desligar_auto(self):
        self._historico([6000, 6400, 5800, 6200])
        p = self.g.produtos[0]
        p.auto = False
        self.assertEqual(self.g.limits(p).origem, "manual")

    def test_pausa_quando_bloqueado(self):
        import requests
        resp = requests.Response()
        resp.status_code = 403
        erro = requests.HTTPError(response=resp)
        self.assertTrue(self.G.is_block(erro))
        self.g._falhou("kabum", erro)
        primeira = self.g.pausada_ate["kabum"] - time.time()
        self.g._falhou("kabum", erro)
        segunda = self.g.pausada_ate["kabum"] - time.time()
        self.assertAlmostEqual(primeira, 5 * 60, delta=5)
        self.assertAlmostEqual(segunda, 10 * 60, delta=5)
        self.g._ok("kabum")
        self.assertEqual(self.g.bloqueios["kabum"], 0)

    def test_resumo_uma_vez_por_dia(self):
        self._historico([6000, 6100, 6200])
        self.g.talvez_resumo()
        self.g.talvez_resumo()
        self.assertEqual(len(self.enviadas), 1)
        self.assertIn("Resumo do Garimpo", self.enviadas[0])
        self.assertIn("Menor hoje", self.enviadas[0])


# ---------------------------------------------------------------- Pichau
from garimpo.stores import pichau  # noqa: E402


def pichau_produto(id_, nome, avista, parcelado, estoque="IN_STOCK", especial=None, openbox=0):
    return {
        "id": id_, "sku": f"SKU{id_}", "url_key": f"produto-{id_}", "name": nome,
        "is_openbox": openbox, "stock_status": estoque, "special_price": especial,
        "pichau_prices": {"avista": avista, "avista_discount": 15, "avista_method": "PIX",
                          "final_price": parcelado, "max_installments": 12,
                          "__typename": "PichauPrices"},
        "__typename": "SimpleProduct",
    }


def pichau_html(produtos, total_paginas=18):
    # imita o "flight" do Next.js: registros "<id>:<json>" por linha, em vários pushes
    registro = {"products": {"items": produtos, "total_count": 625,
                             "page_info": {"total_pages": total_paginas, "current_page": 1}}}
    flight = '0:["$","html",null,{}]\n1a:T42,texto qualquer\n5:' + json.dumps(registro) + "\n"
    meio = len(flight) // 2  # o JSON pode vir quebrado entre dois pushes
    partes = [flight[:meio], flight[meio:]]
    scripts = "".join(f"<script>self.__next_f.push([1,{json.dumps(p)}])</script>" for p in partes)
    return f"<html><body>{scripts}</body></html>"


PICHAU_ITENS = [
    pichau_produto(63286, "Placa de Video Zotac GeForce RTX 5060 Ti Twin Edge OC White, 16GB, GDDR7, 128-bit",
                   5699.99, 6705.87, especial=6705.87),
    pichau_produto(64690, "Placa de Video Palit GeForce RTX 5060 Ti Infinity 3, 16GB, GDDR7, 128-bit",
                   5799.99, 6823.52),
    pichau_produto(59446, "Placa de Video Palit GeForce RTX 5060 Ti White OC, 8GB, GDDR7, 128-bit",
                   3999.99, 4705.87),
    pichau_produto(1, "Placa de Video Teste RTX 5060 Ti, 16GB, GDDR7", 4000, 4700, openbox=1),
    pichau_produto(2, "Placa de Video Outra RTX 5060 Ti, 16GB, GDDR7", 4100, 4800, estoque="OUT_OF_STOCK"),
    pichau_produto(57313, "PC Gamer Pichau Fobos III, Intel i7-12700KF, GeForce RTX 5060 Ti 16GB",
                   13398.98, 15763.51),
]


class TestPichau(unittest.TestCase):
    def setUp(self):
        self.ofertas, self.paginas = pichau.parse_search_html(pichau_html(PICHAU_ITENS))
        self.por_codigo = {o.code: o for o in self.ofertas}

    def test_le_produtos_e_paginas(self):
        self.assertEqual(len(self.ofertas), len(PICHAU_ITENS))
        self.assertEqual(self.paginas, 18)

    def test_precos(self):
        o = self.por_codigo["63286"]
        self.assertEqual((o.price_avista, o.price_parcelado), (5699.99, 6705.87))
        self.assertEqual(o.url, "https://www.pichau.com.br/produto-63286")
        self.assertEqual(o.promo, "promoção")
        self.assertTrue(o.official and o.available)

    def test_estoque_e_openbox(self):
        self.assertFalse(self.por_codigo["2"].available)
        self.assertTrue(self.por_codigo["1"].openbox)

    def test_filtros(self):
        p = Product(key="rtx", nome="RTX", incluir=[r"^placa de v[ií]deo", r"5060\s*ti", r"16\s*g"],
                    excluir=[r"\b8\s*gb\b", "pc gamer"])
        aceitos = {o.code for o in self.ofertas if p.matches(o)}
        self.assertEqual(aceitos, {"63286", "64690"})  # sem 8GB, open box, esgotado e PC
        p.aceitar_openbox = True
        self.assertIn("1", {o.code for o in self.ofertas if p.matches(o)})

    def test_pagina_bloqueada(self):
        with self.assertRaises(ValueError):
            pichau.parse_search_html("<html>Just a moment...</html>")

    def test_url_busca(self):
        self.assertEqual(pichau.search_url("rtx 5060 ti", 2),
                         "https://www.pichau.com.br/search?q=rtx+5060+ti&page=2")


# ---------------------------------------------------------- GPU Bipolar
from garimpo.stores import gpubipolar  # noqa: E402

PLANILHA_CSV = (
    '"RTX-5050 R","Foto","Nome","À vista","Parcelado","Site"\n'
    '"RTX-5060-16GB-TI","","","","",""\n'
    '"R","Foto","Nome","","","Site"\n'
    '"01","","GPU PCYES RTX 5060 TI 16GB GDDR7 128-BITS 3X DP  1X HDMI BLACK - PVRTX5060TIB2F16G","R$ 5.073,00","R$ 6.390,96","CC"\n'
    '"02","","Placa de Vídeo PcYes GeForce RTX 5060 Ti 16GB GDDR7 128-bit PVRTX5060TIB2F16G","R$ 5.299,99","R$ 6.235,32","SN"\n'
    '"03","","Placa de Video Zotac GeForce RTX 5060 Ti Twin Edge OC White 16GB GDDR7 128-bit","R$ 5.699,99","R$ 6.705,84","Pichau"\n'
    '"04","","Placa de Vídeo ASUS DUAL RTX 5060 TI O16G NVIDIA GeForce, 16GB GDDR7, 2602MHz, 128 bits","R$ 6.399,99","R$ 6.736,83","Kabum"\n'
    '"05","","Placa de Vídeo MSI RTX 5060 Ti 8GB GDDR7","R$ 3.999,99","R$ 4.705,87","Terabyte"\n'
    '"","","Atualizado: 2026-12-13 14:37:59 (-3 GMT)","","",""\n'
)


class TestGpuBipolar(unittest.TestCase):
    def test_parse(self):
        ofertas = gpubipolar.parse_csv(PLANILHA_CSV)
        self.assertEqual(len(ofertas), 5)
        pichau_ = next(o for o in ofertas if o.store == "pichau")
        self.assertEqual((pichau_.price_avista, pichau_.price_parcelado), (5699.99, 6705.84))
        self.assertEqual(pichau_.seller, "Pichau (via GPU Bipolar)")
        self.assertTrue(pichau_.available)

    def test_preco(self):
        self.assertEqual(gpubipolar.brl_to_float("R$ 6.390,96"), 6390.96)
        self.assertIsNone(gpubipolar.brl_to_float(""))

    def test_dedupe_com_loja_direta(self):
        """A KaBuM lida direto ganha da cópia da KaBuM que vem na planilha."""
        import garimpo.__main__ as G
        G.time.sleep = lambda s: None
        tmp = tempfile.TemporaryDirectory()
        cfg = os.path.join(tmp.name, "c.yaml")
        with open(cfg, "w", encoding="utf-8") as f:
            f.write(
                "produtos:\n  rtx:\n    nome: RTX\n"
                "    buscas: {gpubipolar: ['GPU NVIDIA'], kabum: ['rtx 5060 ti 16gb']}\n"
                "    incluir: ['5060\\s*ti', '16\\s*g']\n    excluir: ['\\b8\\s*gb\\b', 'pc gamer']\n"
            )
        g = G.Garimpo(cfg, os.path.join(tmp.name, "g.db"))
        orig_k, orig_b = kabum.fetch, gpubipolar.fetch
        kabum.fetch = lambda s, t, max_pages=2: kabum.parse_search_html(busca_html(ITENS), now=NOW)[0]
        gpubipolar.fetch = lambda s, t, max_pages=1: gpubipolar.parse_csv(PLANILHA_CSV)
        try:
            ofertas = g.coletar(g.produtos[0])
        finally:
            kabum.fetch, gpubipolar.fetch = orig_k, orig_b
            g.db.conn.close()
            tmp.cleanup()
        kabum_asus = [o for o in ofertas if o.store == "kabum" and "ASUS DUAL" in o.name]
        self.assertEqual(len(kabum_asus), 1)                 # sem duplicata
        self.assertEqual(kabum_asus[0].seller, "KaBuM!")      # veio da leitura direta
        self.assertIn("pichau", {o.store for o in ofertas})  # Pichau chega pela planilha
