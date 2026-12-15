import unittest
from unittest.mock import Mock, patch

import requests

from garimpo.__main__ import Garimpo
from garimpo.models import Product, Offer


CARD = """<div data-component-type="s-search-result" data-asin="B012345678"><h2>SSD</h2>
<span class="a-price"><span class="a-offscreen">R$ 200,00</span></span></div>"""
NEXT = '<a rel="next" href="/s?page=2">Mais</a>'


def pagina(html, status=200):
    r = requests.Response()
    r.status_code = status
    r.encoding = 'utf-8'
    r._content = html.encode()
    r.url = 'https://example.org/privado'
    return r


@patch('time.sleep')
class Resiliencia(unittest.TestCase):
    def setUp(self):
        self.g = Garimpo('config.example.yaml', ':memory:')
        self.addCleanup(self.g.session.close)
        self.addCleanup(self.g.db.conn.close)
        self.g.tg = Mock()
        self.p = Product('ssd', 'SSD', ['SSD'], buscas={'amazon': ['ssd']})
        self.g.produtos = [self.p]
        self.g.geral = {'paginas': 2}

    def test_parcial_sem_falso_retorno_de_estoque(self, sleep):
        g = self.g
        ausente = Offer('amazon', 'A012345678', 'SSD', '', '', False, 90, 90, True)
        g.db.mark_alert('ssd', ausente, 'teto:avista', 90)
        with patch.object(g.session, 'get', side_effect=[pagina(CARD + NEXT), pagina('inesperado'), pagina(CARD)]):
            g.rodada()
            row, = g.db.saude()
            self.assertEqual(row['estado'], 'parcial')
            self.assertIn('página 2', row['motivo'])
            self.assertIsNone(row['sucesso'])
            self.assertNotIn('amazon', g.lojas_ok)
            self.assertIn(('amazon', ausente.code), g.db.alerted_items('ssd'))
            stats = g.db.stats('ssd', 30)
            assert stats is not None
            self.assertEqual(stats['avista']['mediana'], 200)
            self.assertIsNone(stats['parcelado'])
            g.rodada()
            row, = g.db.saude()
            self.assertEqual((row['estado'], row['consecutivas']), ('ok', 0))
            self.assertNotIn(('amazon', ausente.code), g.db.alerted_items('ssd'))

    def test_bloqueio_parcial_respeita_pausa(self, sleep):
        with patch.object(self.g.session, 'get', side_effect=[pagina(CARD + NEXT), pagina('', 429)]) as get:
            ofertas = self.g.coletar(self.p)
            self.assertEqual([o.code for o in ofertas], ['B012345678'])
            self.assertEqual(self.g.coletar(self.p), [])
            self.assertEqual(get.call_count, 2)
            row, = self.g.db.saude()
            self.assertEqual((row['estado'], row['motivo']), ('parcial', 'página 2: HTTP 429'))

    def test_timeout_parcial_sem_url(self, sleep):
        with patch.object(self.g.session, 'get', side_effect=[pagina(CARD + NEXT), requests.Timeout('privado')]):
            with self.assertLogs(level='ERROR') as log:
                self.assertEqual(len(self.g.coletar(self.p)), 1)
            self.assertNotIn('privado', str(log.output))
            row, = self.g.db.saude()
            self.assertEqual(row['motivo'], 'página 2: Timeout')

    def test_primeira_falha_nao_inventa_ofertas(self, sleep):
        with patch.object(self.g.session, 'get', return_value=pagina('', 503)):
            self.assertEqual(self.g.coletar(self.p), [])
            row, = self.g.db.saude()
            self.assertEqual((row['estado'], row['motivo']), ('bloqueado', 'página 1: HTTP 503'))
