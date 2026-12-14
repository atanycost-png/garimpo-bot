import hashlib
import sqlite3
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from garimpo.__main__ import Garimpo
from garimpo import descoberta as d, radar
from garimpo.models import Offer
from garimpo.radar_auto import Radar
from garimpo.telegram import Telegram


class Revisao(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        cfg = Path(tmp.name) / 'c.yaml'
        cfg.write_text('produtos: {cpu: {nome: CPU, incluir: [], auto: false, alvo_avista: 100}}')
        self.path = str(cfg.with_suffix('.db'))
        self.g = g = Garimpo(str(cfg), self.path)
        self.addCleanup(g.db.conn.close)
        self.addCleanup(g.session.close)
        self.o = Offer('kabum', '1', 'CPU', 'https://example.org', 'Loja', True, 90, 120, True)
        g.coletar = Mock(return_value=[self.o])
        g.tg.send = Mock(return_value=True)

    def test_recusa(self):
        g = self.g
        g.tg.send.side_effect = [False, True]
        g.rodada()
        self.assertFalse(g.db.alerted_items('cpu'))
        g.rodada()
        g.rodada()
        self.assertEqual(g.tg.send.call_count, 2)

    def test_sigilo(self):
        sess = Mock()
        sess.post.side_effect = requests.ConnectionError('/botMARCADOR/sendMessage')
        with self.assertLogs('garimpo.telegram') as logs:
            self.assertFalse(Telegram(sess, 'MARCADOR', 'chat').send('ok'))
        self.assertNotIn('MARCADOR', str(logs.output))

    def test_quedas_independentes(self):
        g = self.g
        g.rodada()
        g.coletar.return_value = [replace(self.o, price_avista=70)]
        g.rodada()
        self.assertEqual(g.tg.send.call_count, 2)
        g.coletar.return_value = [replace(self.o, price_avista=70, price_parcelado=110)]
        g.rodada()
        self.assertEqual(g.tg.send.call_count, 2)
        g.produtos[0].alvo_parcelado = 115
        g.rodada()
        g.rodada()
        self.assertEqual(g.tg.send.call_count, 3)
        g.coletar.return_value = [replace(self.o, price_avista=70, price_parcelado=105)]
        g.rodada()
        self.assertEqual(g.tg.send.call_count, 4)

    def test_legado(self):
        g = self.g
        g.db.save('cpu', [self.o])
        g.db.mark_alert('cpu', self.o, 'alvo', 120)
        g.rodada()
        g.tg.send.assert_not_called()
        g.coletar.return_value = [replace(self.o, price_avista=70)]
        g.rodada()
        g.tg.send.assert_called_once()
    @patch('requests.get')
    def test_ml_mesmo_catalogo(self, get):
        base = 'https://www.mercadolivre.com.br/rtx/p/MLB12345678'
        def ler(ids):
            get.return_value.text = '<table data-slot="table"><tbody>' + ''.join(
                f'<tr><td>RTX 5060 Ti 16GB</td><td>mercado-livre</td><td>GPU</td><td>'
                f'<a href="{base}?pdp_filters=item_id%3AMLB{i}&amp;utm_source=x">'
                f'<span data-valor-real="R$ {i},00"></span></a></td></tr>' for i in ids
            ) + '</tbody></table>'
            return sorted(d.hardwarebarato('rtx-5060-ti-16gb', {}), key=lambda x: x.preco)
        itens = ler([800, 900])
        self.assertEqual(len(itens), 2)
        self.assertEqual(itens, ler([900, 800]))
        antigo = hashlib.sha256(base[8:].encode()).hexdigest()[:24]
        radar.registrar(self.path, [replace(itens[0], codigo=antigo)])
        self.assertEqual(list(radar.registrar(self.path, itens).values()), ['repetida', 'nova'])
        db = self.g.db.conn
        self.assertEqual(db.execute('select count(*) from radar_eventos').fetchone()[0], 2)
        self.assertEqual(db.execute('select count(*) from radar_eventos where codigo=?', (antigo,)).fetchone()[0], 0)
        self.assertEqual(d.codigo_hb(base+'#wid=MLB800'), itens[0].codigo)
        self.assertNotEqual(d.codigo_hb(base+'?variation=1'), d.codigo_hb(base+'?variation=2'))
