import io
import os
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
from unittest.mock import patch

from garimpo.__main__ import main
from garimpo.db import DB
from garimpo.descoberta import Candidato


class TestRadar(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "garimpo.db")
        self.db = DB(self.path)
        self.addCleanup(self.db.conn.close)
        self.item = Candidato("magalu", "Zoom", "42", "SSD", 100, "https://example.org")

    def cli(self, *args):
        buf = io.StringIO()
        with patch.dict(os.environ, DB_PATH=self.path), redirect_stdout(buf), \
                patch("garimpo.__main__.Garimpo") as bot:
            main(["garimpo", *args])
            bot.assert_not_called()
        return buf.getvalue()

    def test_rodadas_isoladas(self):
        with patch("garimpo.descoberta.magalu", return_value=[self.item]):
            self.cli("descobrir", "magalu", "ssd")
            self.assertFalse(self.db.conn.execute("SELECT name FROM sqlite_master WHERE name LIKE 'radar_%'").fetchall())
            self.assertIn("nova", self.cli("radar", "magalu", "ssd"))
            self.assertIn("repetida", self.cli("radar", "magalu", "disco"))
        for table in ("observacoes", "alertas", "saude_lojas", "meta"):
            self.assertEqual(self.db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM radar_eventos").fetchone()[0], 1)
        self.assertEqual(self.db.conn.execute("SELECT vistas FROM radar_ofertas").fetchone()[0], 2)
    def test_eventos_em_centavos(self):
        from garimpo.radar import registrar
        for preco, cupom, tipo in [(100, "", "nova"), (100.001, "", "repetida"),
                                  (98.50, "VIP", "queda+cupom"), (105, "VIP", "alta"),
                                  (105, "", "cupom"), (104, "", "queda")]:
            item = replace(self.item, preco=preco, cupom=cupom)
            self.assertEqual(registrar(self.path, [item])[item], tipo)
        linhas = self.db.conn.execute("SELECT anterior, centavos, cupom_anterior, cupom, notificado_em "
                                     "FROM radar_eventos ORDER BY id").fetchall()
        self.assertEqual(len(linhas), 5)
        self.assertEqual(linhas[1], (10000, 9850, "", "VIP", None))
        self.assertEqual(linhas[-2], (10500, 10500, "VIP", "", None))
        outro = replace(self.item, fonte="Promobit")
        self.assertEqual(registrar(self.path, [outro])[outro], "nova")
    def test_historico_offline_e_validade(self):
        from garimpo.radar import registrar
        ts = 1800000000
        promocao = replace(self.item, fonte="Promobit", publicado=datetime.fromtimestamp(ts, timezone.utc))
        with patch("time.time", return_value=ts):
            registrar(self.path, [promocao, self.item])
            registrar(self.path, [])
            with patch("requests.get") as get:
                self.assertIn("Zoom", self.cli("radar", "historico"))
                self.assertIn("Promobit", self.cli("radar", "listar"))
                get.assert_not_called()
        with patch("time.time", return_value=ts + 97 * 3600):
            texto = self.cli("radar", "listar")
            self.assertIn("fora da janela", texto)
            self.assertIn("desatualizada", texto)
            self.assertNotIn("encerrada", texto)
        self.assertEqual(self.db.conn.execute("SELECT COUNT(*) FROM radar_eventos").fetchone()[0], 2)
    def test_encerramento_explicito_e_reabertura(self):
        import json
        from unittest.mock import Mock
        item = replace(self.item, loja="pichau", fonte="Promobit", publicado=datetime.now(timezone.utc))
        with patch("garimpo.descoberta.promobit", return_value=[item]):
            self.cli("radar", "pichau", "ssd")
        with patch("garimpo.descoberta.promobit", side_effect=ValueError("falha")):
            with self.assertRaises(SystemExit):
                self.cli("radar", "pichau", "ssd")
        self.assertNotIn("encerrada", self.cli("radar", "listar"))
        closed = dict(offerStatusName="FINISHED", storeDomain="pichau.com.br", offerId=42)
        data = {"props": {"pageProps": {"serverOffers": {"offers": [closed]}}}}
        page = Mock(text=f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>')
        with patch("requests.get", return_value=page):
            self.cli("radar", "pichau", "ssd")
            self.cli("radar", "pichau", "ssd")
        self.assertIn("encerrada", self.cli("radar", "listar"))
        self.assertEqual(self.cli("radar", "historico").count("[encerrada]"), 1)
        with patch("garimpo.descoberta.promobit", return_value=[item]):
            self.assertIn("reaberta", self.cli("radar", "pichau", "ssd"))

    def test_rollback_de_lote(self):
        from garimpo.radar import registrar
        registrar(self.path, [])
        self.db.conn.execute("CREATE TRIGGER falhar BEFORE INSERT ON radar_ofertas WHEN NEW.codigo='99' "
                             "BEGIN SELECT RAISE(ABORT, 'erro de teste'); END")
        with self.assertRaises(sqlite3.IntegrityError):
            registrar(self.path, [self.item, replace(self.item, codigo="99")])
        for table in ("radar_ofertas", "radar_eventos"):
            self.assertEqual(self.db.conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0], 0)
