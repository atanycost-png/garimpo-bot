import time
import unittest
from unittest.mock import Mock, patch

from garimpo.__main__ import Garimpo
from garimpo.models import Offer, Product


class Estavel(unittest.TestCase):
    def setUp(self):
        self.g = Garimpo("config.example.yaml", ":memory:")
        self.addCleanup(self.g.db.conn.close)
        self.addCleanup(self.g.session.close)
        self.telegram = Mock()
        self.g.tg = self.telegram
        self.g.geral = {"auto_min_dias": 14}
        self.p = Product("gpu", "GPU", ["GPU"], buscas={"amazon": ["a", "b"]},
                         alvo_parcelado=180, teto_parcelado=210)
        self.g.produtos = [self.p]
        self.o = Offer("amazon", "1", "GPU", "https://example.org", "?", False,
                       100, 100, True, so_pix=True)

    def test_historico_independente(self):
        now = time.time()
        for i in range(14):
            self.g.db.save("gpu", [self.o], now - i * 86400)
        self.assertIsNone((self.g.db.stats("gpu") or {})["parcelado"])
        with patch("builtins.print"):
            self.g.print_stats(30)
        self.g.enviar_resumo()
        self.assertIn("à vista", self.telegram.send.call_args.args[0].lower())
        self.o.so_pix = False
        self.o.price_parcelado = 150
        for i in range(14):
            self.g.db.save("gpu", [self.o], now - i * 86400)
            lim = self.g.limits(self.p)
            self.assertEqual(lim.alvo_avista, 100)
            self.assertEqual((lim.alvo_parcelado, lim.teto_parcelado),
                             (180, 210) if i < 13 else (150, 150))

    @patch("garimpo.__main__.time.sleep")
    @patch("garimpo.__main__.get_store")
    def test_saude_parcial_e_recuperacao(self, store, sleep):
        store.return_value.fetch.side_effect = [[self.o], [], TimeoutError(), [self.o], [], []]
        self.g.coletar(self.p)
        first, = self.g.db.saude()
        self.assertEqual(first["estado"], "ok")
        self.assertIsNotNone(first["sucesso"])
        self.assertEqual(self.g.coletar(self.p), [self.o])
        partial, = self.g.db.saude()
        self.assertEqual(partial["estado"], "parcial")
        self.assertEqual(partial["sucesso"], first["sucesso"])
        self.assertEqual(partial["falhas"], 1)
        self.assertNotIn("amazon", self.g.lojas_ok)
        self.g.coletar(self.p)
        final, = self.g.db.saude()
        self.assertEqual((final["estado"], final["consecutivas"], final["falhas"]), ("vazio", 0, 1))

    @patch("garimpo.__main__.get_store")
    def test_pausa_nao_conta_nova_tentativa(self, store):
        store.return_value.fetch.side_effect = ValueError("página bloqueada")
        self.g.coletar(self.p)
        self.g.coletar(self.p)
        row, = self.g.db.saude()
        self.assertEqual((row["estado"], row["falhas"], row["sucesso"]), ("bloqueado", 1, None))
        self.assertEqual(store.return_value.fetch.call_count, 1)
