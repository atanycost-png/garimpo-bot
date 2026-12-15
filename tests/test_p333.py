import os
import tempfile
import unittest
from pathlib import Path
from dataclasses import replace
from unittest.mock import patch, Mock

import yaml
from garimpo.__main__ import Garimpo
from garimpo.descoberta import Candidato


class Painel(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Path(tmp.name) / "config.yaml"
        cfg.write_text(yaml.safe_dump(dict(geral=dict(resumo_diario="00:00"), produtos={},
            radar=dict(ativo=True, avisar_primeira_rodada=True, buscas=[dict(loja="hardwarebarato", termo="processadores/core-i5-12400f")]))))
        self.g = Garimpo(str(cfg), str(cfg.with_suffix(".db")))
        self.db = self.g.db.conn
        self.addCleanup(self.db.close)
        self.addCleanup(self.g.session.close)
        self.a = Candidato("pichau", "Hardware Barato", "1", "Core i5-12400F BX8071512400F", 900, "https://example.org/a")
        self.b = replace(self.a, loja="terabyte", codigo="2", titulo="Intel Core i5 12400F Com Cooler BX8071512400F", preco=849.99, link="https://example.org/b")

    def rodada(self, itens, ok=True):
        with patch("garimpo.descoberta.hardwarebarato", return_value=itens), patch("garimpo.telegram.Telegram.send", return_value=ok) as send:
            self.g.radar.rodada()
            return send

    def test_agrupa_e_retenta(self):
        self.rodada([self.a, self.b], False).assert_called_once()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM radar_pendentes").fetchone()[0], 2)
        send = self.rodada([self.a, self.b])
        send.assert_called_once()
        texto = send.call_args.args[0]
        self.assertLess(texto.index("terabyte"), texto.index("pichau"))
        for valor in ("849,99", "900,00", self.a.link, self.b.link):
            self.assertIn(valor, texto)
        self.assertEqual(self.db.execute("SELECT COUNT(notificado_em) FROM radar_eventos").fetchone()[0], 2)
        self.rodada([self.a, self.b]).assert_not_called()

    def test_sem_codigo_nao_junta(self):
        outro = replace(self.b, titulo="Intel Core i5 12400F OEM")
        self.assertEqual(self.rodada([self.a, outro]).call_count, 2)
    def test_retencao(self):
        self.rodada([self.a, self.b], False)
        with self.db as db:
            db.execute("UPDATE radar_eventos SET ts=1")
            db.execute("UPDATE radar_ofertas SET ultima=1 WHERE codigo='1'")
            db.execute("UPDATE radar_pendentes SET reserva=0")
        self.g.radar.ultima_limpeza = None
        self.rodada([])
        for tabela in ("radar_eventos", "radar_pendentes", "radar_ofertas"):
            self.assertEqual(self.db.execute(f"SELECT COUNT(*) FROM {tabela}").fetchone()[0], 1)
        self.assertEqual(self.db.execute("SELECT codigo FROM radar_ofertas").fetchone()[0], "2")
        self.rodada([self.b]).assert_called_once()

    def test_dias_invalidos(self):
        from garimpo.radar_auto import Radar
        for valor in (True, 0, -1, 1.5):
            with self.assertRaises(SystemExit):
                Radar({"historico_dias": valor}, ":memory:", {})
    def test_resumo(self):
        self.g.tg.send = Mock(return_value=True)
        self.rodada([self.a, self.b, replace(self.a, codigo="3", titulo="SSD <teste>")])
        self.g.enviar_resumo()
        self.g.tg.send.assert_called_once()
        texto = self.g.tg.send.call_args.args[0]
        for trecho in ("Monitor direto", "Radar", "não confirmados", "&lt;teste&gt;", "pichau", "terabyte"):
            self.assertIn(trecho, texto)
        self.assertEqual(texto.count("BX8071512400F"), 1)
        with self.db as db:
            db.execute("UPDATE radar_ofertas SET encerrada=1 WHERE codigo='1'")
            db.execute("UPDATE radar_ofertas SET ultima=1 WHERE codigo='2'")
            db.execute("UPDATE radar_ofertas SET publicada=1 WHERE codigo='3'")
        self.g.enviar_resumo()
        self.assertNotIn("BX8071512400F", self.g.tg.send.call_args.args[0])
        self.assertNotIn("&lt;teste&gt;", self.g.tg.send.call_args.args[0])

    def test_resumo_falhou(self):
        self.g.tg.send = Mock(return_value=False)
        self.g.talvez_resumo()
        self.assertFalse(self.g.db.get_meta("ultimo_resumo"))
    def test_saude_junta_falhas(self):
        from garimpo.models import Product
        self.g.produtos = [Product("cpu", "CPU", [], buscas={"kabum": ["cpu"]})]
        for _ in range(2):
            self.g.db.registrar_saude("cpu", "kabum", "erro", "HTTP 503")
            with patch("garimpo.descoberta.hardwarebarato", side_effect=ValueError("layout")):
                self.g.radar.rodada()
        with patch("builtins.print") as out:
            self.g.print_saude()
        texto = str(out.call_args_list)
        self.assertIn("Hardware Barato", texto)
        self.assertIn("kabum", texto)
        self.assertIn("2 falhas recorrentes", texto)
        self.rodada([])
        with patch("builtins.print") as out:
            self.g.print_saude()
        self.assertIn("1 falha recorrente", str(out.call_args_list))

    def test_chat_separado_e_limite(self):
        self.g.radar.buscas[0]["teto"] = 850
        self.rodada([self.a, self.b])
        with patch.dict(os.environ, TELEGRAM_RADAR_CHAT_ID="outro", TELEGRAM_CHAT_ID="principal"):
            self.assertNotIn("terabyte", self.g.montar_resumo())
            self.g.radar.cfg["incluir_no_resumo"] = True
            texto = self.g.montar_resumo()
            self.assertIn("terabyte", texto)
            self.assertNotIn("pichau", texto)
    def test_titulo_preserva_codigo(self):
        nome = "Intel Core i5-12400F " + "detalhes " * 17 + "BX8071512400F"
        self.rodada([replace(self.a, titulo=nome, preco=700), self.b])
        self.assertIn("BX8071512400F", self.g.montar_resumo())

    def test_retencao_nao_apaga_recente(self):
        self.rodada([self.a])
        with self.db as db:
            db.execute("UPDATE radar_eventos SET ts=1")
        self.g.radar.ultima_limpeza = None
        self.rodada([self.a]).assert_not_called()
        self.assertEqual(self.db.execute("SELECT COUNT(*) FROM radar_eventos").fetchone()[0], 0)
        self.assertEqual(self.db.execute("SELECT vistas FROM radar_ofertas").fetchone()[0], 2)
