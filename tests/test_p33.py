import os
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import yaml

from garimpo.__main__ import load_config, main
from garimpo.descoberta import Candidato
from garimpo.radar_auto import Radar


class Unificado(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Path(tmp.name) / "config.yaml"
        self.db = str(Path(tmp.name) / "teste.db")
        self.regra = dict(ativo=True, fontes=["zoom"], herdar_limites=True)
        self.produto = dict(nome="SSD", buscas={"kabum": ["ssd nvme"]}, incluir=["ssd", "nvme"],
                            excluir=["kit"], alvo_avista=90, teto_avista=100, teto_parcelado=200,
                            radar=self.regra)
        self.config = dict(produtos={"ssd": self.produto}, radar=dict(ativo=True, avisar_primeira_rodada=True))
        self.item = Candidato("magalu", "Zoom", "1", "SSD NVMe", 100, "https://example.org")

    def app(self):
        self.cfg.write_text(yaml.safe_dump(self.config))
        geral, produtos = load_config(str(self.cfg))
        self.assertEqual(produtos[0].buscas, {"kabum": ["ssd nvme"]})
        return Radar(geral["radar"], self.db, {})

    @patch("garimpo.telegram.Telegram.send", return_value=True)
    @patch("garimpo.descoberta.magalu")
    def test_heranca(self, zoom, send):
        zoom.return_value = [self.item, replace(self.item, codigo="2", preco=101),
                             replace(self.item, codigo="3", titulo="Kit SSD NVMe"),
                             replace(self.item, codigo="4", titulo="SSD SATA")]
        self.app().rodada()
        zoom.assert_called_once_with("ssd nvme", {})
        send.assert_called_once()
        self.assertIn("teto", send.call_args.args[0].lower())
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM radar_ofertas").fetchone()[0], 2)
            self.assertFalse(db.execute("SELECT 1 FROM sqlite_master WHERE name='observacoes'").fetchone())
    @patch("garimpo.telegram.Telegram.send", return_value=True)
    @patch("garimpo.descoberta.magalu")
    def test_cruzar_teto_e_alvo(self, zoom, send):
        radar = self.app()
        for preco in (101, 100, 99, 91, 90, 90):
            zoom.return_value = [replace(self.item, preco=preco)]
            radar.rodada()
        self.assertEqual(send.call_count, 3)
        self.assertIn("alvo", send.call_args.args[0])

    @patch("garimpo.telegram.Telegram.send", return_value=True)
    @patch("garimpo.descoberta.magalu")
    def test_consulta_compartilhada(self, zoom, send):
        self.config["radar"]["buscas"] = [dict(termo="ssd nvme", loja="magalu", incluir=["pro"], teto=150)]
        zoom.return_value = [replace(self.item, preco=110), replace(self.item, preco=140, codigo="2", titulo="SSD NVMe Pro")]
        self.app().rodada()
        zoom.assert_called_once()
        send.assert_called_once()
        self.assertIn("140,00", send.call_args.args[0])

    def test_invalidos(self):
        for opcao in (dict(fontes=["errada"]), dict(herdar_limites="false"), dict(incluir=["["]),
                      dict(herdar_limites=False, teto=-1), dict(herdar_limites=False, alvo=101, teto=100)):
            self.produto["radar"] = dict(self.regra, **opcao)
            with self.assertRaises(SystemExit):
                self.app()
        self.produto["radar"] = self.regra
        del self.produto["alvo_avista"], self.produto["teto_avista"]
        with self.assertRaises(SystemExit):
            self.app()

    @patch("garimpo.descoberta.magalu")
    @patch("requests.Session.post")
    def test_simular(self, post, zoom):
        self.config["radar"]["ativo"] = False
        self.app()
        zoom.return_value = [self.item]
        with patch.dict(os.environ, CONFIG=str(self.cfg), DB_PATH=self.db), patch("builtins.print") as out:
            main(["garimpo", "radar", "simular"])
        self.assertIn("100,00", str(out.call_args_list))
        self.assertFalse(Path(self.db).exists())
        post.assert_not_called()
    @patch("garimpo.telegram.Telegram.send", return_value=True)
    @patch("garimpo.descoberta.magalu")
    def test_anuncio_em_termos_diferentes(self, zoom, send):
        self.config["radar"]["buscas"] = [dict(termo="ssd", loja="magalu", teto=80)]
        zoom.return_value = [self.item]
        self.app().rodada()
        send.assert_called_once()
        with sqlite3.connect(self.db) as db:
            self.assertEqual(db.execute("SELECT vistas FROM radar_ofertas").fetchone()[0], 1)
    @patch("garimpo.telegram.Telegram.send")
    @patch("garimpo.descoberta.magalu")
    def test_open_box(self, zoom, send):
        zoom.return_value = [replace(self.item, titulo="SSD NVMe Open Box")]
        self.app().rodada()
        send.assert_not_called()
