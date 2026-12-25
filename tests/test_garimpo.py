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
        self.g.tg.send = lambda text: self.enviadas.append(text) or True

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


# ------------------------------------------------------------------ VTEX
from garimpo.stores import get_store  # noqa: E402
from garimpo.stores import vtex  # noqa: E402

PIX15 = [{"Name": "Pix 15%", "GeneralValues": {},
          "Conditions": {"MinimumQuantity": 0, "Parameters": [{"Name": "PaymentMethodId", "Value": "125"}]},
          "Effects": {"Parameters": [{"Name": "PercentualDiscount", "Value": "15"}]}}]


def vtex_produto(pid, nome, preco, qtd=10, promos=PIX15, seller_id="1", seller="waz"):
    return {
        "productId": pid, "productName": nome,
        "link": f"https://www.waz.com.br/produto-{pid}/p",
        "items": [{
            "itemId": pid, "nameComplete": nome,
            "sellers": [{"sellerId": seller_id, "sellerName": seller, "sellerDefault": True,
                         "commertialOffer": {
                             "Price": preco, "ListPrice": preco, "AvailableQuantity": qtd,
                             "IsAvailable": qtd > 0, "PromotionTeasers": promos,
                             "Installments": [{"PaymentSystemName": "Visa", "NumberOfInstallments": 10,
                                               "Value": round(preco / 10, 2), "InterestRate": 0}]}}],
        }],
    }


WAZ_ITENS = [
    vtex_produto("134032", "Placa de vídeo - ASUS Dual GeForce RTX 5060 Ti OC (16GB GDDR7) - 90YV0MH0-M0NA00", 6588.22),
    vtex_produto("2", "Placa de vídeo NVIDIA RTX5060TI - PNY (16GB GDDR7)", 4705.87, qtd=0),
    vtex_produto("3", "Placa de vídeo sem pix", 1000.0, promos=[]),
    vtex_produto("4", "Placa de vídeo parceiro", 2000.0, seller_id="77", seller="Outra Loja"),
    vtex_produto("5", "Produto sem preço", 0),
]


class FakeResp:
    def __init__(self, data, resources):
        self._data, self.status_code = data, 206
        self.headers = {"resources": resources}

    def json(self):
        return self._data

    def raise_for_status(self):
        pass


class FakeSession:
    def __init__(self, pages):
        self.pages, self.urls = pages, []

    def get(self, url, timeout=None):
        self.urls.append(url)
        return self.pages[len(self.urls) - 1]


class TestVtex(unittest.TestCase):
    def setUp(self):
        self.ofertas = {o.code: o for o in vtex.parse_products(WAZ_ITENS, "waz")}

    def test_pix_e_cartao(self):
        o = self.ofertas["134032"]
        self.assertEqual(o.price_parcelado, 6588.22)
        self.assertEqual(o.price_avista, 5599.99)  # 15% no PIX, igual ao site
        self.assertTrue(o.available and o.official)
        self.assertEqual(o.url, "https://www.waz.com.br/produto-134032/p")

    def test_sem_promocao_pix(self):
        o = self.ofertas["3"]
        self.assertEqual(o.price_avista, o.price_parcelado)

    def test_estoque_vendedor_e_preco_zero(self):
        self.assertFalse(self.ofertas["2"].available)
        self.assertFalse(self.ofertas["4"].official)
        self.assertNotIn("5", self.ofertas)

    def test_paginacao(self):
        loja = vtex.VtexStore("waz", "www.waz.com.br")
        sess = FakeSession([FakeResp(WAZ_ITENS, "0-49/120"), FakeResp(WAZ_ITENS[:1], "50-99/120")])
        ofertas = loja.fetch(sess, "rtx 5060 ti", max_pages=2, delay=0)
        self.assertEqual(len(sess.urls), 2)
        self.assertIn("ft=rtx%205060%20ti&_from=50&_to=99", sess.urls[1])
        self.assertEqual(len(ofertas), 5)

    def test_para_quando_acaba(self):
        loja = vtex.VtexStore("waz", "www.waz.com.br")
        sess = FakeSession([FakeResp(WAZ_ITENS, "0-49/30")])
        loja.fetch(sess, "x", max_pages=3, delay=0)
        self.assertEqual(len(sess.urls), 1)

    def test_loja_vtex_por_dominio(self):
        loja = get_store("vtex:www.exemplo.com.br")
        self.assertEqual(loja.base, "https://www.exemplo.com.br")
        self.assertIsNone(get_store("nao-existe"))


# -------------------------------------------------------------- Patoloco
from garimpo.stores import patoloco  # noqa: E402


def patoloco_card(vid, nome, slug, avista=None, parcelas=None, valor=None):
    if avista:
        preco = (
            '<div class="wapper-product-price"><div class="tag-promotion-2 promo1">25% DE DESCONTO</div>'
            '<p class="price-old"><del class="text-muted">R$ 5.252,06</del></p>'
            f'<p class="price-new"><span class="text-success">R$</span> <span class="h1 text-success">{avista}</span> '
            '<span class="text-success">à vista</span><br><span class="text-success">no PIX ou boleto c/ 15% de desconto</span></p>'
            f'<p class="price-installment">em até <b class="text-success">{parcelas}x</b> de <b class="text-success">R$ {valor}</b></p></div>'
        )
    else:
        preco = '<div class="wapper-product-price"><span class="text-danger">PRODUTO INDISPONÍVEL</span></div>'
    return (
        '<article class="product clearfix col-xs-12 col-sm-6 col-md-3">'
        '<form class="form-ajax-adicionar-ao-carrinho" action="https://patoloco.com.br/carrinho/actions/adicionar/" method="post">'
        f'<div class="row clearfix"><a href="https://patoloco.com.br/{slug}"><div class="product-image"></div></a>'
        f'<div class="product-info"><a href="https://patoloco.com.br/{slug}"><h3 class="tit">{nome}</h3></a>{preco}</div>'
        f'<input type="hidden" name="produto_variacao_id[{vid}]" value="1"></div></form></article>'
    )


PATOLOCO_HTML = (
    '<html><body><form action="https://patoloco.com.br/busca/" method="get"><input name="buscar-por"></form>'
    '<div class="product-list">'
    + patoloco_card(3974, "Placa de Vídeo GALAX NVIDIA GeForce RTX 5060 1-Click OC, 8GB",
                    "placa-de-video-galax-rtx-5060", "3.348,19", 12, "328,25")
    + patoloco_card(4123, "Placa de Video GALAX GeForce RTX 5060 Ti 1-Click OC V2 8GB", "galax-5060-ti")
    + '</div><ul class="pagination"><li><a href="https://patoloco.com.br/busca/2">2</a></li>'
    '<li><a href="https://patoloco.com.br/busca/3">3</a></li><li><a href="#">Próximo</a></li></ul></body></html>'
)


class TestPatoloco(unittest.TestCase):
    def setUp(self):
        self.ofertas, self.paginas = patoloco.parse_search_html(PATOLOCO_HTML)
        self.por_codigo = {o.code: o for o in self.ofertas}

    def test_precos(self):
        o = self.por_codigo["3974"]
        self.assertEqual(o.price_avista, 3348.19)
        self.assertEqual(o.price_parcelado, 3939.0)  # 12 x 328,25
        self.assertTrue(o.available)
        self.assertEqual(o.url, "https://patoloco.com.br/placa-de-video-galax-rtx-5060")
        self.assertEqual(o.promo, "promoção")

    def test_indisponivel(self):
        self.assertFalse(self.por_codigo["4123"].available)

    def test_paginas_e_url(self):
        self.assertEqual(self.paginas, 3)
        self.assertEqual(patoloco.search_url("rtx 5060", 2), "https://patoloco.com.br/busca/2?buscar-por=rtx+5060")

    def test_pagina_estranha(self):
        with self.assertRaises(ValueError):
            patoloco.parse_search_html("<html>Access denied</html>")


# ------------------------------------------------------------- Alligator
from garimpo.stores import dooca  # noqa: E402


def dooca_card(pid, nome, slug, pix=None, parcelas=None, valor=None, total=None):
    meta = (f'<div class="NETREVIEWS_PRODUCT_STARS" data-product-id="{pid}" data-product-name="{nome}" '
            f'data-product-url="https://www.alligatorshop.com.br/{slug}" data-product-price="1"></div>')
    if pix:
        preco = (
            f'<div class="product-card-price m-creditcard_pix f-pix mb-0"><span class="text discount">R$ 8.428,92</span>'
            f'<span class="price total">R$ {pix}</span><span class="text">no pix</span></div>'
            f'<div class="product-card-price creditcard"><span class="discount">R$ 8.428,92</span>'
            f'<span class="price total">R$ {total}</span><span class="text until">em até</span> <b>{parcelas}x</b> '
            f'<span class="text of">de</span> <b>R$ {valor}</b> <span class="text interest">sem juros</span></div>'
            '<button class="btn product-buy-button w-100">Comprar</button>'
        )
    else:
        preco = ('<div class="product-out-of-stock text-center">'
                 '<button class="product-outsotck-button btn w-100 no-stock">Esgotado</button></div>')
    return (f'<div class="product-card p-3"><a href="/{slug}">{meta}<div class="product-title">'
            f'<p class="text m-0">{nome[:30]}...</p></div>{preco}</a></div>')


def alligator_html(cards):
    # a loja repete os cards (celular e computador)
    bloco = "".join(cards)
    return ('<html><body><form action="/produtos"><input name="q"></form>'
            f'<div class="product-list row">{bloco}</div><div class="product-list row">{bloco}</div></body></html>')


ALLIGATOR_HTML = alligator_html([
    dooca_card(111, "Placa de Vídeo Zotac Gaming NVIDIA GeForce RTX 5060 Ti Twin Edge OC 16GB GDDR7",
               "placa-de-video-zotac-5060-ti-16gb", "6.089,90", 12, "597,05", "7.164,59"),
    dooca_card(222, "Placa de Vídeo Asus Dual NVIDIA GeForce RTX 5060 Ti OC 16GB", "asus-dual-5060-ti"),
])


class TestAlligator(unittest.TestCase):
    def setUp(self):
        self.ofertas = {o.code: o for o in dooca.parse_search_html(
            ALLIGATOR_HTML, "alligator", "https://www.alligatorshop.com.br")}

    def test_sem_duplicata_e_nome_completo(self):
        self.assertEqual(len(self.ofertas), 2)
        self.assertEqual(self.ofertas["111"].name,
                         "Placa de Vídeo Zotac Gaming NVIDIA GeForce RTX 5060 Ti Twin Edge OC 16GB GDDR7")

    def test_precos(self):
        o = self.ofertas["111"]
        self.assertEqual((o.price_avista, o.price_parcelado), (6089.90, 7164.60))  # 12 x 597,05
        self.assertEqual(o.url, "https://www.alligatorshop.com.br/placa-de-video-zotac-5060-ti-16gb")
        self.assertTrue(o.available)

    def test_esgotado(self):
        self.assertFalse(self.ofertas["222"].available)

    def test_paginacao_para_sem_novidade(self):
        loja = dooca.DoocaStore("alligator", "https://www.alligatorshop.com.br")
        resp = type("R", (), {"text": ALLIGATOR_HTML, "raise_for_status": lambda self: None})()
        urls = []

        class S:
            def get(self, url, timeout=None):
                urls.append(url)
                return resp

        ofertas = loja.fetch(S(), "rtx 5060 ti", max_pages=3, delay=0)
        self.assertEqual(len(urls), 2)  # página 2 repetiu a 1 -> para
        self.assertEqual([o.code for o in ofertas], ["111"])  # esgotado sem preço fica de fora
        self.assertTrue(urls[1].endswith("&page=2"))


# -------------------------------------------------------------- ITX Gamer
from garimpo.stores import itxgamer  # noqa: E402


def itx_item(nome, slug, pix, parcelas, valor):
    return (
        '<li class="showcase-item"><div class="showcase-product card">'
        '<div class="showcase-product_image card-image"><div class="showcase-offer-tag"><p>20%</p></div>'
        f'<a class="showcase-product_link" href="/{slug}"></a></div>'
        f'<div class="card-header"><h3><a class="showcase-product_link showcase-product_link_title" href="/{slug}" title="{nome}">{nome[:40]}</a></h3></div>'
        '<div class="card-footer"><div class="showcase-prices"><del class="showcase-prices_strike">R$ 5.892,00</del>'
        f'<p class="showcase-prices_price"><b>R$ {pix}</b> <span>à vista no PIX</span></p>'
        f'<p class="showcase-prices_plots">ou até <b>{parcelas}x</b> de <b>R$ {valor}</b> <span>sem juros</span></p></div>'
        f'<a class="showcase-product_buy btn" href="/{slug}">Comprar</a></div></div></li>'
    )


ITX_HTML = (
    '<html><head><title>ITX Gamer</title></head><body><ul class="showcase-list">'
    + itx_item("Placa de Vídeo MSI NVIDIA GeForce RTX 5060 Ti Shadow 2X OC Plus, 16GB, GDDR7",
               "placa-de-video-msi-5060-ti-shadow-16gb", "8.490,85", 18, "554,96")
    + itx_item("Placa de Vídeo Gigabyte NVIDIA GeForce RTX 5060 Ti Windforce, 8GB, GDDR7",
               "placa-de-video-gigabyte-5060-ti-8gb", "4.699,00", 18, "307,12")
    + '</ul><div class="search-options-pagination float-left"><a href="javascript:void(0)"></a>'
    '<a href="/busca/x?pag=1">1</a><a href="/busca/x?pag=2">2</a><a href="/busca/x?pag=8">... 8</a></div></body></html>'
)


class TestItxGamer(unittest.TestCase):
    def setUp(self):
        ofertas, self.paginas = itxgamer.parse_search_html(ITX_HTML)
        self.ofertas = {o.code: o for o in ofertas}

    def test_precos_e_nome(self):
        o = self.ofertas["placa-de-video-gigabyte-5060-ti-8gb"]
        self.assertEqual((o.price_avista, o.price_parcelado), (4699.00, 5528.16))  # 18 x 307,12
        self.assertEqual(o.name, "Placa de Vídeo Gigabyte NVIDIA GeForce RTX 5060 Ti Windforce, 8GB, GDDR7")
        self.assertEqual(o.url, "https://www.itxgamer.com.br/placa-de-video-gigabyte-5060-ti-8gb")
        self.assertTrue(o.available)

    def test_paginas_e_url(self):
        self.assertEqual(self.paginas, 8)
        self.assertEqual(itxgamer.search_url("rtx 5060 ti", 2),
                         "https://www.itxgamer.com.br/busca/rtx%205060%20ti?qtdPag=48&pag=2")


# ---------------------------------------------------------------- Inpower
from garimpo.stores import linx  # noqa: E402


def linx_item(pid, nome, slug, pix, cartao, disp="I"):
    li_cls = "col" if disp == "I" else "col not-purchasable"
    return (
        f'<li class="product-{pid} {li_cls}"><div class="product-line" data-availability="{disp}" data-brand="X" data-product-id="{pid}">'
        f'<a class="link-product relative" href="/{slug}"><h3>{nome}</h3>'
        '<div class="info"><div class="price"><div class="priceContainer">'
        f'<small class="savings"><span class="instant-price"><b>R$ {pix}</b></span></small>'
        f'<small class="savings"><strong class="sale-price hassavings"><span>R$ {cartao}</span></strong></small>'
        '</div></div></div></a></div></li>'
    )


INPOWER_HTML = (
    '<html><body><form action="/pesquisa" method="get"><input name="t"></form><ul>'
    + linx_item(1158767, "Placa de Video Galax GeForce RTX 5060 TI 1-CLICK OC 16GB GDDR7",
                "placa-de-video-galax-5060-ti-16gb", "4.049,91", "4.499,90", disp="O")
    + linx_item(55, "Placa de Vídeo Galax GeForce RTX 3050 6GB", "galax-3050", "1.799,10", "1.999,00")
    + '</ul><a href="/pesquisa?t=x&pg=2">2</a><a href="/pesquisa?t=x&pg=7">7</a></body></html>'
)


class TestInpower(unittest.TestCase):
    def setUp(self):
        ofertas, self.paginas = linx.parse_search_html(INPOWER_HTML, "inpower", "https://www.inpower.com.br", "Inpower")
        self.ofertas = {o.code: o for o in ofertas}

    def test_precos(self):
        o = self.ofertas["55"]
        self.assertEqual((o.price_avista, o.price_parcelado), (1799.10, 1999.00))
        self.assertEqual(o.url, "https://www.inpower.com.br/galax-3050")
        self.assertEqual(o.seller, "Inpower")
        self.assertTrue(o.available)

    def test_esgotado_mostra_preco_antigo_mas_nao_conta(self):
        o = self.ofertas["1158767"]
        self.assertFalse(o.available)
        self.assertEqual(o.price_avista, 4049.91)

    def test_paginas_e_url(self):
        self.assertEqual(self.paginas, 7)
        loja = linx.LinxStore("inpower", "https://www.inpower.com.br")
        self.assertEqual(loja.search_url("rtx 5060", 2), "https://www.inpower.com.br/pesquisa?t=rtx+5060&pg=2")


# --------------------------------------------------------------- Microgem
from garimpo.stores import fbits  # noqa: E402


def fbits_item(pid, nome, slug, valor=None, parcelas=None, parcela=None, boleto=None):
    if valor:
        preco = (
            '<div class="spotPreco"><div class="precoPor"><span class="fbits-moeda">R$</span>'
            f'<span class="fbits-valor">{valor}</span><span class="fbits-avista">à vista</span></div>'
            f'<div class="precoParcela"><span class="fbits-quantidadeParcelas">{parcelas}</span>x de '
            f'<span class="fbits-parcela">R$ {parcela}</span></div>'
            f'<span class="fbits-spot-preco-boleto-container"><span class="fbits-spot-boleto-valor">R$ {boleto}</span></span></div>'
            f'<div class="botoesSpot"><a class="bt adicionar" data-produtoid="{pid}">+</a></div>'
        )
    else:
        preco = '<div class="spotIndisponivel">Indisponível</div>'
    return (
        '<div class="fbits-item-lista-spot"><div class="spot"><div class="spotContent">'
        f'<a class="spot-parte-dois" href="/produto/{slug}"><h3 class="spotTitle">{nome}</h3></a>{preco}'
        '</div></div></div>'
    )


MICROGEM_HTML = (
    '<html><body><form action="/busca"><input name="busca"></form>'
    + fbits_item(108726, "Placa De Vídeo Msi Rtx 5060 Ti Ventus 2X Oc Black Plus 16Gb Gddr7 128",
                 "msi-5060-ti-16gb", "6.818,10", 12, "568,18", "5.999,93")
    + fbits_item(None, "Placa De Vídeo Pny Rtx 5060 Ti Oc 16Gb Gddr7", "pny-5060-ti-16gb")
    + '<div class="fbits-paginacao"><a href="/busca?pagina=1">1</a><a href="/busca?pagina=4">4</a><a>&gt;</a></div></body></html>'
)


class TestMicrogem(unittest.TestCase):
    def test_parse(self):
        ofertas, paginas = fbits.parse_search_html(MICROGEM_HTML, "microgem", "https://www.microgem.com.br", "Microgem")
        self.assertEqual(paginas, 4)
        self.assertEqual(len(ofertas), 1)  # indisponível sem preço fica de fora
        o = ofertas[0]
        self.assertEqual(o.code, "108726")
        self.assertEqual((o.price_avista, o.price_parcelado), (5999.93, 6818.10))
        self.assertEqual(o.url, "https://www.microgem.com.br/produto/msi-5060-ti-16gb")
        self.assertTrue(o.available)

    def test_url(self):
        loja = fbits.FbitsStore("microgem", "https://www.microgem.com.br")
        self.assertEqual(loja.search_url("rtx 5060", 2), "https://www.microgem.com.br/busca?busca=rtx+5060&pagina=2")


# ---------------------------------------------------------- Guerra Digital
from garimpo.stores import nuvemshop  # noqa: E402


def nuvem_item(pid, nome, slug, preco, pix, stock, disponivel=True):
    variantes = json.dumps([{"product_id": pid, "price_number": preco, "available": disponivel,
                             "price_with_payment_discount_short": pix, "stock": stock,
                             "has_promotional_price": False}]).replace('"', "&quot;")
    return (
        f'<div class="js-item-product item item-product" data-product-id="{pid}">'
        f'<div class="js-product-container" data-variants="{variantes}">'
        f'<a class="item-link" href="https://www.guerradigital.com.br/produtos/{slug}/" title="{nome[:20]}">'
        f'<div class="js-item-name item-name">{nome}</div></a></div></div>'
    )


GUERRA_HTML = (
    '<html><body><form action="/search/"><input name="q"></form>'
    + nuvem_item(387631830, "ASUS PRIME-RTX 5060 TI O16G NVIDIA GeForce, 16GB GDDR7, 128-bit",
                 "asus-prime-rtx-5060-ti-o16g", 6799, "R$5.779,15", 4)
    + nuvem_item(368478348, "PCYES NVIDIA GeForce RTX 5060 Ti, 16GB, GDDR7", "pcyes-5060-ti",
                 5999, "R$5.099,15", 0, disponivel=False)
    + '</body></html>'
)


class TestGuerraDigital(unittest.TestCase):
    def setUp(self):
        self.ofertas = {o.code: o for o in nuvemshop.parse_search_html(
            GUERRA_HTML, "guerradigital", "https://www.guerradigital.com.br", "Guerra Digital")}

    def test_precos(self):
        o = self.ofertas["387631830"]
        self.assertEqual((o.price_avista, o.price_parcelado), (5779.15, 6799.0))
        self.assertEqual(o.url, "https://www.guerradigital.com.br/produtos/asus-prime-rtx-5060-ti-o16g/")
        self.assertEqual(o.name, "ASUS PRIME-RTX 5060 TI O16G NVIDIA GeForce, 16GB GDDR7, 128-bit")
        self.assertTrue(o.available)

    def test_esgotado(self):
        self.assertFalse(self.ofertas["368478348"].available)

    def test_url(self):
        loja = nuvemshop.NuvemshopStore("guerradigital", "https://www.guerradigital.com.br")
        self.assertEqual(loja.search_url("rtx 5060", 2),
                         "https://www.guerradigital.com.br/search/page/2/?q=rtx+5060")


# ------------------------------------------------------------------ FGTEC
from garimpo.stores import fgtec  # noqa: E402


def fgtec_card(pid, nome, slug, pix, regular):
    return (
        '<form class="item product product-item product_addtocart_form m2c-showcase-card" action="/checkout/cart/add/">'
        f'<h3 class="product-item-name"><a class="product-item-link" href="https://www.fgtec.com.br/{slug}.html">{nome}</a></h3>'
        f'<div class="mage2-installments" data-mage2-installments-product-id="{pid}" data-mage2-installments-price="{regular.replace(".", "").replace(",", ".")}">'
        '<div class="m2c-classic-pix-lockup"><p><span>Valor no Pix</span></p>'
        f'<p><span class="m2c-classic-pix-price">R$ {pix}</span><span>no Pix</span></p>'
        f'<p class="m2c-classic-regular-price">R$ {regular}</p></div>'
        '<div class="payment-installments">12x de R$ 624,17</div></div></form>'
    )


FGTEC_HTML = (
    '<html><body><form action="https://www.fgtec.com.br/catalogsearch/result/"><input name="q"></form>'
    '<p class="toolbar-amount">22 itens</p>'
    + fgtec_card(6577, "Placa de VÍ­deo Asus Prime GeForce RTX 5060 Ti OC 16GB GDDR7",
                 "placa-asus-prime-5060-ti-16gb", "6.366,50", "7.490,00")
    + '</body></html>'
)


class TestFgtec(unittest.TestCase):
    def test_parse(self):
        ofertas = fgtec.parse_search_html(FGTEC_HTML)
        self.assertEqual(len(ofertas), 1)
        o = ofertas[0]
        self.assertEqual(o.code, "6577")
        self.assertEqual((o.price_avista, o.price_parcelado), (6366.50, 7490.00))
        self.assertEqual(o.name, "Placa de VÍdeo Asus Prime GeForce RTX 5060 Ti OC 16GB GDDR7")  # sem o hífen invisível
        self.assertEqual(o.url, "https://www.fgtec.com.br/placa-asus-prime-5060-ti-16gb.html")
        self.assertTrue(o.available)

    def test_url(self):
        self.assertEqual(fgtec.search_url("rtx 5060", 2),
                         "https://www.fgtec.com.br/catalogsearch/result/?q=rtx+5060&p=2")


# ------------------------------------------------------- Enifler (só PIX)
def enifler_card(pid, nome, slug, pix):
    meta = (f'<div class="NETREVIEWS_PRODUCT_STARS" data-product-id="{pid}" data-product-name="{nome}" '
            f'data-product-url="https://www.enifler.com.br/{slug}"></div>')
    return (f'<div class="product-card"><a href="/{slug}">{meta}<p class="text m-0">{nome[:30]}</p>'
            f'<div class="product-card-price m-only_pix f-pix mb-0"><span class="text discount">R$ 5.304,24</span>'
            f'<span class="price total">R$ {pix}</span><span class="text">no pix</span></div>'
            '<button class="btn product-buy-button">Comprar</button></a></div>')


class TestSoPix(unittest.TestCase):
    def setUp(self):
        html = ('<html><body><form action="/produtos"></form>'
                + enifler_card(9307154, "Placa de Vídeo MSI GeForce RTX 5060 Ventus 2X OC, 8GB", "msi-5060", "4.114,99")
                + "</body></html>")
        self.o = dooca.parse_search_html(html, "enifler", "https://www.enifler.com.br")[0]

    def test_enifler_marca_so_pix(self):
        self.assertTrue(self.o.so_pix)
        self.assertEqual(self.o.price_avista, 4114.99)
        self.assertEqual(self.o.preco_ref, 4114.99)

    def test_limite_do_cartao_nao_vale_para_so_pix(self):
        # PIX de 4.114,99 está abaixo do alvo do CARTÃO, mas o cartão é desconhecido: não alerta
        self.assertIsNone(level(self.o, Limits(alvo_parcelado=5000, teto_parcelado=6000)))
        self.assertEqual(level(self.o, Limits(alvo_avista=4200)), "alvo")

    def test_estatistica_do_cartao_ignora_so_pix(self):
        tmp = tempfile.TemporaryDirectory()
        db = DB(os.path.join(tmp.name, "t.db"))
        db.save("x", [oferta("a", 6000, 5100), self.o])
        s = db.stats("x", 30)
        self.assertEqual(s["parcelado"]["min"], 6000)   # o 4.114,99 só-PIX não entra no cartão
        self.assertEqual(s["avista"]["min"], 4114.99)   # mas entra no à vista
        self.assertEqual(db.min_ever("x"), 6000)
        db.conn.close()
        tmp.cleanup()

    def test_banco_antigo_ganha_coluna(self):
        import sqlite3
        tmp = tempfile.TemporaryDirectory()
        path = os.path.join(tmp.name, "velho.db")
        c = sqlite3.connect(path)
        c.execute("""CREATE TABLE observacoes (ts INTEGER, dia TEXT, produto TEXT, loja TEXT, codigo TEXT,
                     nome TEXT, vendedor TEXT, preco_avista REAL, preco_parcelado REAL, url TEXT)""")
        c.execute("INSERT INTO observacoes VALUES (1,'2026-12-01','x','kabum','1','n','v',10,12,'u')")
        c.commit()
        c.close()
        db = DB(path)
        db.save("x", [oferta("b", 11, 9)])
        self.assertEqual(db.conn.execute("SELECT COUNT(*) FROM observacoes WHERE so_pix=0").fetchone()[0], 2)
        db.conn.close()
        tmp.cleanup()


# ------------------------------------------------- correções da revisão
class TestRevisao(unittest.TestCase):
    def setUp(self):
        import garimpo.__main__ as G
        self.G = G
        G.time.sleep = lambda s: None
        self.tmp = tempfile.TemporaryDirectory()
        self.cfg = os.path.join(self.tmp.name, "c.yaml")
        with open(self.cfg, "w", encoding="utf-8") as f:
            f.write("produtos:\n  rtx:\n    nome: RTX\n    buscas: {kabum: ['x']}\n    incluir: ['.']\n"
                    "    auto: false\n    alvo_parcelado: 5000\n    teto_parcelado: 6000\n")
        self.g = G.Garimpo(self.cfg, os.path.join(self.tmp.name, "g.db"))
        self.enviadas = []
        self.g.tg.send = lambda text: self.enviadas.append(text) or True
        self.vitrine = []            # o que a "loja" devolve em cada rodada
        self.falhar = False
        self._orig = kabum.fetch

        def fake_fetch(session, termo, max_pages=2):
            if self.falhar:
                raise ValueError("KaBuM: __NEXT_DATA__ não encontrado (página bloqueada ou layout mudou)")
            return list(self.vitrine)
        kabum.fetch = fake_fetch

    def tearDown(self):
        kabum.fetch = self._orig
        self.g.db.conn.close()
        self.tmp.cleanup()

    def test_p25_nunca_abaixo_do_minimo(self):
        self.g.db.save("rtx", [oferta("a", 6000, 5000)], time.time() - 86400)
        self.g.db.save("rtx", [oferta("a", 6400, 5400)])
        s = self.g.db.stats("rtx", 30)
        self.assertGreaterEqual(s["parcelado"]["p25"], 6000)

    def test_volta_ao_estoque_alerta_de_novo(self):
        self.vitrine = [oferta("a", 4900)]
        self.g.rodada()
        self.assertEqual(len(self.enviadas), 1)
        for n in (1, 2, 3):
            self.vitrine = []
            for _ in range(n):
                self.g.rodada()
            if n < 3:
                self.vitrine = [oferta("a", 4900)]
                self.g.rodada()
                self.assertEqual(len(self.enviadas), 1)
        self.vitrine = [oferta("a", 4900)]     # voltou pelo mesmo preço
        self.g.rodada()
        self.assertEqual(len(self.enviadas), 2)

    def test_loja_fora_do_ar_nao_rearma(self):
        self.vitrine = [oferta("a", 4900)]
        self.g.rodada()
        self.falhar = True                     # a loja falhou: não dá pra saber se esgotou
        self.g.rodada()
        self.falhar = False
        self.g.pausada_ate.clear()
        self.g.rodada()
        self.assertEqual(len(self.enviadas), 1)

    def test_subiu_e_caiu_alerta_de_novo(self):
        self.vitrine = [oferta("a", 5900)]
        self.g.rodada()                        # teto
        self.vitrine = [oferta("a", 6500)]
        self.g.rodada()                        # acima do teto: rearma
        self.vitrine = [oferta("a", 5900)]
        self.g.rodada()                        # caiu de novo: avisa
        self.assertEqual(len(self.enviadas), 2)

    def test_alvo_nao_vira_teto_quando_sobe(self):
        self.vitrine = [oferta("a", 4900)]
        self.g.rodada()                        # alvo
        self.vitrine = [oferta("a", 5500)]
        self.g.rodada()                        # subiu para a faixa do teto: sem alerta
        self.assertEqual(len(self.enviadas), 1)

    def test_hora_config(self):
        self.assertEqual(self.G.hora_config(1260), "21:00")   # YAML lê 21:00 sem aspas como 1260
        self.assertEqual(self.G.hora_config("9:00"), "09:00")
        self.assertEqual(self.G.hora_config("21:30"), "21:30")
        self.assertIsNone(self.G.hora_config(None))

    def test_config_invalido_mensagem_clara(self):
        ruim = os.path.join(self.tmp.name, "ruim.yaml")
        with open(ruim, "w", encoding="utf-8") as f:
            f.write("produtos:\n  x:\n    nome: X\n    incluir: ['(']\n")
        with self.assertRaises(SystemExit) as ctx:
            self.G.load_config(ruim)
        self.assertIn("expressão regular inválida", str(ctx.exception))
        with open(ruim, "w", encoding="utf-8") as f:
            f.write("produtos:\n  x:\n    nome: X\n    incluir: []\n    campo_errado: 1\n")
        with self.assertRaises(SystemExit) as ctx:
            self.G.load_config(ruim)
        self.assertIn("campo desconhecido", str(ctx.exception))
        with open(ruim, "w", encoding="utf-8") as f:
            f.write("")
        self.assertEqual(self.G.load_config(ruim), ({}, []))

    def test_limpeza_do_historico(self):
        self.g.db.save("rtx", [oferta("a", 6000)], time.time() - 400 * 86400)
        self.g.db.save("rtx", [oferta("a", 6000)])
        self.assertEqual(self.g.db.prune(365), 1)

    def test_mensagem_longa_dividida(self):
        from garimpo.telegram import Telegram
        partes = []

        class T(Telegram):
            def __init__(self):
                super().__init__(None, "t", "c")

        t = T()
        orig = Telegram.send

        def send(self, text):
            if len(text) > self.LIMITE:
                return orig(self, text)
            partes.append(text)
            return True
        T.send = send
        t.send("\n".join(["linha " * 20] * 100))
        self.assertGreater(len(partes), 1)
        self.assertTrue(all(len(p) <= 4000 for p in partes))


class TestItx404(unittest.TestCase):
    def test_busca_sem_resultado_nao_e_erro(self):
        resp = type("R", (), {"status_code": 404, "text": "Not Found",
                              "raise_for_status": lambda self: (_ for _ in ()).throw(AssertionError("não devia"))})()

        class S:
            def get(self, url, timeout=None):
                return resp

        self.assertEqual(itxgamer.fetch(S(), "peerless assassin"), [])