import os
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

import requests
import yaml

from garimpo.__main__ import Garimpo, main
from garimpo.descoberta import Candidato


class RadarAutoTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cfg = Path(tmp.name) / "config.yaml"
        self.db = str(Path(tmp.name) / "teste.db")
        env = patch.dict(os.environ, CONFIG=str(self.cfg), DB_PATH=self.db,
                         TELEGRAM_TOKEN="simulado", TELEGRAM_CHAT_ID="principal", TELEGRAM_RADAR_CHAT_ID="")
        env.start()
        self.addCleanup(env.stop)
        self.regra = {"loja": "magalu", "termo": "ssd"}
        self.item = Candidato("magalu", "Zoom", "1", "SSD <A&B>", 100, "https://example.org")
        self.configurar()

    def configurar(self, **opts):
        radar = {"ativo": True, "buscas": [self.regra], **opts}
        self.cfg.write_text(yaml.safe_dump({"radar": radar, "produtos": {}}))

    def app(self):
        g = Garimpo(str(self.cfg), self.db)
        self.addCleanup(g.session.close)
        self.addCleanup(g.db.conn.close)
        return g

    @patch("requests.Session.post")
    @patch("garimpo.descoberta.magalu")
    def test_silencio_reinicio_e_queda(self, zoom, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"ok": True}
        g = self.app()
        self.assertIsNotNone(getattr(g, "radar", None))
        zoom.return_value = [self.item]
        g.radar.rodada()
        post.assert_not_called()
        g = self.app()
        zoom.return_value = [replace(self.item, preco=99)]
        g.radar.rodada()
        post.assert_not_called()
        zoom.return_value = [replace(self.item, preco=95)]
        g.radar.rodada()
        g.radar.rodada()
        post.assert_called_once()
        self.assertIn("botsimulado/", post.call_args.args[0])
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["chat_id"], "principal")
        self.assertIn("Radar", payload["text"])
        self.assertIn("&lt;A&amp;B&gt;", payload["text"])
        self.assertIn("95,00", payload["text"])
        self.assertIn("99,00", payload["text"])
        self.assertEqual(g.db.conn.execute("SELECT COUNT(notificado_em) FROM radar_eventos").fetchone()[0], 1)
        self.assertEqual(g.db.conn.execute("SELECT COUNT(*) FROM observacoes").fetchone()[0], 0)
    @patch("requests.Session.post")
    @patch("garimpo.descoberta.promobit")
    @patch("garimpo.descoberta.magalu")
    def test_fonte_falha_tem_primeira_silenciosa_propria(self, zoom, promo, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"ok": True}
        self.configurar(buscas=[dict(self.regra, loja="todas", gpu="RTX 5060 Ti", vram_gb=16)])
        os.environ["TELEGRAM_RADAR_CHAT_ID"] = "promocoes"
        g = self.app()
        zoom.return_value = []
        gpu = replace(self.item, titulo="RTX5060TI 16GB", fonte="Promobit", loja="pichau")
        def consultar(loja, *args, **kwargs):
            if loja == "pichau":
                raise requests.Timeout()
            return []
        promo.side_effect = consultar
        g.radar.rodada()
        promo.side_effect = lambda loja, *a, **kw: [gpu] if loja == "pichau" else []
        g.radar.rodada()
        post.assert_not_called()
        gpu = replace(gpu, cupom="VIP<10")
        zoom.return_value = [replace(self.item, titulo="RTX5060TI 8GB")]
        g.radar.rodada()
        post.assert_called_once()
        payload = post.call_args.kwargs["json"]
        self.assertEqual(payload["chat_id"], "promocoes")
        self.assertIn("VIP&lt;10", payload["text"])
        self.assertIn("botsimulado/", post.call_args.args[0])

    @patch("requests.Session.post")
    @patch("garimpo.descoberta.magalu")
    def test_falha_sem_recibo_nem_token_no_log(self, zoom, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"ok": True}
        self.configurar(avisar_primeira_rodada=True)
        g = self.app()
        zoom.return_value = [self.item]
        post.side_effect = requests.Timeout("botsimulado/segredo")
        with self.assertLogs("garimpo.radar", "WARNING") as logs:
            g.radar.rodada()
        self.assertNotIn("segredo", str(logs.output))
        self.assertIsNone(g.db.conn.execute("SELECT notificado_em FROM radar_eventos").fetchone()[0])
        post.side_effect = None
        g.radar.rodada()
        g.radar.rodada()
        self.assertEqual(post.call_count, 2)
        self.assertIsNotNone(g.db.conn.execute("SELECT notificado_em FROM radar_eventos").fetchone()[0])
    @patch("requests.Session.post")
    @patch("garimpo.descoberta.magalu")
    def test_simular_isolado(self, zoom, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"ok": True}
        zoom.return_value = [self.item]
        with patch("builtins.print") as saida:
            main(["garimpo", "radar", "simular"])
        self.assertIn("SSD", str(saida.call_args_list))
        self.assertFalse(Path(self.db).exists())
        post.assert_not_called()

    def test_config(self):
        for opts in (dict(ativo="false"), dict(intervalo_minutos=0), dict(buscas=[]),
                     dict(alertar_novas="false"), dict(buscas=[{"termo":"ssd", "loja":"erro"}])):
            self.configurar(**opts)
            with self.assertRaises(SystemExit):
                self.app()

    def test_agenda(self):
        g = self.app()
        with patch.object(g.radar, "rodada", side_effect=ValueError), patch("time.sleep", side_effect=KeyboardInterrupt) as pausa:
            with self.assertRaises(KeyboardInterrupt):
                g.radar.loop()
            pausa.assert_called_once_with(900)

    @patch("threading.Thread.start")
    def test_loop_opcional(self, start):
        for ativo in (False, True):
            self.configurar(ativo=ativo)
            g = self.app()
            with patch.object(g, "rodada", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
                g.loop()
            self.assertEqual(start.call_count, int(ativo))
    @patch("requests.Session.post")
    @patch("garimpo.descoberta.magalu")
    def test_descarta_pendencia_superada(self, zoom, post):
        post.return_value.status_code = 200
        post.return_value.json.return_value = {"ok": True}
        self.configurar(avisar_primeira_rodada=True)
        g = self.app()
        zoom.return_value = [self.item]
        post.return_value.status_code = 503
        g.radar.rodada()
        zoom.return_value = [replace(self.item, preco=110)]
        g.radar.rodada()
        post.assert_called_once()
        self.assertEqual(g.db.conn.execute("SELECT COUNT(*) FROM radar_pendentes").fetchone()[0], 0)