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
