import json
import unittest
from unittest.mock import Mock, patch

from garimpo.__main__ import main


class Descoberta(unittest.TestCase):
    def test_magalu_isolada(self):
        offer = dict(name="RTX 5060 Ti 16GB", merchantName="Magazine Luiza", type="offer",
                     price=5000, sourceId="123", marketplace=False)
        hits = [offer, offer, dict(offer, sourceId="124", marketplace=True),
                dict(offer, sourceId="125", merchantName="Outra"),
                dict(offer, sourceId="126", price=-1), dict(offer, sourceId="127", type="product")]
        data = {"props": {"initialReduxState": {"hits": {"hits": hits}}}}
        page = Mock(text=f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>')
        with patch("requests.get", return_value=page), patch("garimpo.__main__.Garimpo") as bot, \
                patch("builtins.print") as output:
            main(["garimpo", "descobrir", "magalu", "rtx 5060 ti"])
        bot.assert_not_called()
        result = str(output.call_args_list)
        self.assertEqual(result.count("oid="), 1)
        self.assertIn("oid=123", result)
        self.assertIn("5.000,00", result)
        self.assertNotIn("PIX", result)

    def test_estrutura_ausente_nao_e_busca_vazia(self):
        with patch("requests.get", return_value=Mock(text="<title>Aviso</title>")):
            with self.assertRaisesRegex(SystemExit, "Zoom"):
                main(["garimpo", "descobrir", "magalu", "ssd"])

    def test_promobit_filtra_publicacoes(self):
        from datetime import datetime, timedelta, timezone
        now = datetime.now(timezone.utc)
        o = dict(offerId=25, offerStatusName="APPROVED", offerPriceType="NORMAL",
                 offerPrice=500, offerTitle="Memória DDR5", offerSlug="memoria-25",
                 storeDomain="terabyteshop.com.br", offerCoupon="CUPOM10",
                 offerPublished=(now - timedelta(hours=2)).isoformat())
        invalid = [dict(offerStatusName="FINISHED"), dict(offerStatusName="RESTRICTED"),
                   dict(storeDomain="outra.com.br"), dict(offerPrice=0), dict(offerTitle="GPU"),
                   dict(offerPublished=(now - timedelta(days=5)).isoformat()),
                   dict(offerPublished=(now + timedelta(hours=1)).isoformat()),
                   dict(offerPublished="inválido"), dict(offerSlug="../outro"), dict(offerPriceType="FREE")]
        hits = [o, o] + [dict(o, offerId=i, **fields) for i, fields in enumerate(invalid, 100)]
        data = {"props": {"pageProps": {"serverOffers": {"offers": hits}}}}
        resp = Mock(text=f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>')
        with patch("requests.get", return_value=resp), patch("garimpo.__main__.Garimpo") as bot, \
                patch("builtins.print") as output:
            main(["garimpo", "descobrir", "terabyte", "memoria ddr5"])
        bot.assert_not_called()
        result = str(output.call_args_list)
        self.assertEqual(result.count("/oferta/"), 1)
        self.assertIn("CUPOM10", result)
        self.assertIn("500,00", result)

    def test_promobit_estrutura_invalida(self):
        with patch("requests.get", return_value=Mock(text="<html></html>")):
            with self.assertRaisesRegex(SystemExit, "Promobit"):
                main(["garimpo", "descobrir", "pichau", "ssd"])
    def test_filtro_gpu_zoom(self):
        nomes = ["RTX5060TI 16GB", "RTX 5060 Ti 8GB + 16GB RAM", "RTX 5060 Ti 8GB",
                 "RTX 5060 Ti 16GB Open Box", "RTX 5070 Ti 16GB", "RTX 5060 Ti sem VRAM"]
        hits = [dict(name=nome, merchantName="Magazine Luiza", type="offer", price=5000,
                     sourceId=str(i), marketplace=False) for i, nome in enumerate(nomes)]
        data = {"props": {"initialReduxState": {"hits": {"hits": hits}}}}
        page = Mock(text=f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>')
        with patch("requests.get", return_value=page), patch("builtins.print") as output:
            main(["garimpo", "descobrir", "magalu", "rtx", "--gpu", "RTX 5060 Ti", "--vram", "16"])
        result = str(output.call_args_list)
        self.assertEqual(result.count("oid="), 1)
        self.assertIn("oid=0", result)

    def test_vram_sem_gpu_nao_consulta(self):
        with patch("requests.get") as get, self.assertRaisesRegex(SystemExit, "gpu"):
            main(["garimpo", "descobrir", "magalu", "rtx", "--vram", "16"])
        get.assert_not_called()
    def test_grupos_preservam_variantes_e_condicoes(self):
        from garimpo.descoberta import Candidato, agrupar
        def item(codigo, nome, fonte="Zoom", loja="magalu", cupom=""):
            return Candidato(loja, fonte, codigo, nome, 4500, "https://example.org/" + codigo, cupom=cupom)
        nome = "ASUS RTX 5060 Ti 16GB 90YV0MP2-M0NA00"
        a = item("1", nome)
        b = item("1", "ASUS RTX5060TI 16 GB (90yv0mp2-m0na00)", "Promobit", cupom="VIP")
        outros = [item("2", nome.replace("16GB", "8GB")), item("3", nome + " Open Box"),
                  item("4", nome, "Promobit", "terabyte"), item("5", "GPU 16GB"),
                  item("6", "GPU 16GB", "Promobit"), item("7", nome.replace("5060", "5070"))]
        grupos = agrupar([a, a, b, *outros])
        self.assertEqual(len(grupos), 1 + len(outros))
        self.assertIn([a, b], grupos)

    def test_todas_isola_falha_e_nao_grava(self):
        from garimpo.descoberta import Candidato
        item = Candidato("magalu", "Zoom", "1", "RTX 5060 Ti 16GB", 5000, "https://example.org")
        with patch("garimpo.descoberta.magalu", return_value=[item]), \
                patch("garimpo.descoberta.promobit", side_effect=ValueError("layout")), \
                patch("garimpo.__main__.Garimpo") as bot, patch("builtins.print") as output:
            main(["garimpo", "descobrir", "todas", "rtx"])
        bot.assert_not_called()
        self.assertIn("5.000,00", str(output.call_args_list))
        self.assertIn("parcial", str(output.call_args_list))
    def test_nao_agrupa_revisao_diferente(self):
        from garimpo.descoberta import Candidato, agrupar
        nome = "RTX 5060 Ti 16GB GV-N506TWF2OC-16GD"
        itens = [Candidato("magalu", fonte, str(i), nome + sufixo, 5000, "link")
                 for i, (fonte, sufixo) in enumerate([("Zoom", "-A"), ("Promobit", "-B")])]
        self.assertEqual(len(agrupar(itens)), 2)
