import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from garimpo import descoberta as d
from garimpo.radar_auto import Radar
from garimpo.__main__ import main


class Expansao(unittest.TestCase):
    @patch("requests.get")
    def test_ram(self, get):
        get.return_value.text = """<table data-slot="table"><tbody><tr><td>DDR4 8GB</td>
        <td>1x8</td><td>CL22</td><td><a href="https://www.gigantec.com.br/ram">
        <img alt="Gigantec"><span data-valor-real="R$ 300,00"></span></a></td></tr></tbody></table>"""
        item, = d.hardwarebarato("memorias-ram/ddr4-8gb-3200", {})
        self.assertEqual(item.loja, "gigantec")
        for slug in ("../a", "fontes/../x", "placas-mae/a/b/c", "outro/abc"):
            with self.assertRaises(ValueError):
                d.hardwarebarato(slug, {})
        get.assert_called_once()
    @patch("requests.get")
    def test_meli(self, get):
        url = "https://www.mercadolivre.com.br/rtx/p/MLB12345678"
        titulo = "PCYes RTX 5060 Ti 16GB"
        redirect = Mock(status_code=301, headers={"Location": "https://www.mercadolivre.com.br/social/hardwarebarato?ref=abc"})
        pagina = Mock(status_code=200, text=f'<meta property="og:title" content="{titulo}"><a href="{url}">Ir para produto</a>')
        get.side_effect = [redirect, pagina, redirect, pagina, Mock(status_code=302, headers={"Location":"https://evil.org/"})]
        link = "https://meli.la/1z4Kbzw"
        self.assertEqual(d.meli(link, titulo, {}), url)
        self.assertIsNone(d.meli(link, "RTX 5060 Ti 8GB", {}))
        self.assertIsNone(d.meli(link, titulo, {}))
        self.assertTrue(all(not c.kwargs["allow_redirects"] for c in get.call_args_list))
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = str(Path(tmp.name) / "r.db")
        self.cfg = dict(ativo=True, avisar_primeira_rodada=True, buscas=[
            dict(loja="todas", termo="rtx 5060 ti", gpu="RTX 5060 Ti", vram_gb=16, hardwarebarato=True)])

    @patch("garimpo.descoberta.consultar", return_value=([], set()))
    def test_automatico(self, consulta):
        self.cfg['buscas'].append(dict(loja="hardwarebarato", termo="rtx-5060-ti-16gb", gpu="RTX 5060 Ti", vram_gb=16))
        Radar(self.cfg, self.path, {}).rodada()
        self.assertEqual([c.args[2] for c in consulta.call_args_list if c.args[0] == "Hardware Barato"], ["rtx-5060-ti-16gb"])
    @patch("garimpo.descoberta.consultar")
    def test_saude(self, consulta):
        self.cfg["buscas"] = [dict(loja="magalu", termo="ssd")]
        consulta.side_effect = [([], set()), ValueError("conteúdo privado")]
        for _ in range(2):
            Radar(self.cfg, self.path, {}).rodada()
        with patch.dict("os.environ", DB_PATH=self.path), patch("builtins.print") as out:
            main(["garimpo", "radar", "saude"])
        self.assertIn("Zoom", str(out.call_args_list))
        self.assertIn("falhas=1", str(out.call_args_list))
        self.assertNotIn("privado", str(out.call_args_list))
        with sqlite3.connect(self.path) as db:
            self.assertIsNotNone(db.execute("SELECT sucesso FROM radar_saude").fetchone()[0])
    @patch("garimpo.telegram.Telegram.send", return_value=True)
    @patch("garimpo.descoberta.consultar")
    def test_fontes_distintas(self, consulta, send):
        nome = "RTX 5060 Ti 16GB ZT-B50620Q-10M-NAC"
        def lote(fonte, loja, *args, **kwargs):
            if loja != "magalu":
                return [], set()
            return [d.Candidato(loja, fonte, "1", nome, 5000, "https://example.org")], set()
        consulta.side_effect = lote
        radar = Radar(self.cfg, self.path, {})
        radar.rodada()
        radar.rodada()
        send.assert_called_once()
        with sqlite3.connect(self.path) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM radar_ofertas").fetchone()[0], 2)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM radar_pendentes").fetchone()[0], 0)
    @patch("garimpo.telegram.Telegram.send", return_value=True)
    @patch("garimpo.descoberta.consultar")
    def test_cupom_distinto_nao_suprime(self, consulta, send):
        def lote(fonte, loja, *args, **kwargs):
            if loja != "magalu":
                return [], set()
            return [d.Candidato(loja, fonte, "2", "RTX 5060 Ti 16GB ZT-B50620Q-10M-NAC",
                                5000, "https://example.org", cupom="VIP" if fonte == "Promobit" else "")], set()
        consulta.side_effect = lote
        Radar(self.cfg, self.path, {}).rodada()
        self.assertEqual(send.call_count, 2)

    def test_destino_ml(self):
        self.assertTrue(d.produto_ml("https://www.mercadolivre.com.br/placa/up/MLBU5854073793"))
        for url in ("https://www.mercadolivre.com.br.evil.org/p/MLB12345",
                    "https://www.mercadolivre.com.br/social/loja", "http://produto.mercadolivre.com.br/MLB-1234-gpu"):
            self.assertFalse(d.produto_ml(url))