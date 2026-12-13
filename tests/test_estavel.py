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
        self.g.tg = Mock()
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
        self.assertIsNone(self.g.db.stats("gpu")["parcelado"])
        with patch("builtins.print"):
            self.g.print_stats(30)
        self.g.enviar_resumo()
        self.assertIn("à vista", self.g.tg.send.call_args.args[0].lower())
        self.o.so_pix = False
        self.o.price_parcelado = 150
        for i in range(14):
            self.g.db.save("gpu", [self.o], now - i * 86400)
            lim = self.g.limits(self.p)
            self.assertEqual(lim.alvo_avista, 100)
            self.assertEqual((lim.alvo_parcelado, lim.teto_parcelado),
                             (180, 210) if i < 13 else (150, 150))
