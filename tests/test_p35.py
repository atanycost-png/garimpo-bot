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
            self.assertIn(('amazon', ausente.code), g.db.alerted_items('ssd'))
            g._rearmar_sumidos(self.p, [])
            self.assertIn(('amazon', ausente.code), g.db.alerted_items('ssd'))
            g._rearmar_sumidos(self.p, [])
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

    def test_pausa_por_catalogo_invalido_e_recuperacao(self, sleep):
        g = self.g
        with patch.object(g.session, 'get', side_effect=[pagina('inesperado') for _ in range(3)] + [pagina(CARD)]) as get:
            for _ in range(3):
                g.coletar(self.p)
            self.assertIn('amazon', g.pausada_ate)
            g.coletar(self.p)
            self.assertEqual(get.call_count, 3)
            g.pausada_ate['amazon'] = 0
            self.assertEqual(len(g.coletar(self.p)), 1)
            self.assertEqual((g.falhas['amazon'], g.bloqueios['amazon']), (0, 0))

    def test_hardware_barato_sem_ofertas_nao_importa_historico(self, sleep):
        from garimpo.descoberta import hardwarebarato
        vazio = '<h2>Sem ofertas ativas no momento</h2><p>Esta página continua monitorando Ryzen 7 5700X3D</p>'
        historico = '<table><tbody><tr><td>Histórico de preços R$ 900,00</td></tr></tbody></table>'
        slug = 'processadores/ryzen-7-5700x3d'
        with patch('requests.get', return_value=pagina(vazio + historico)):
            self.assertEqual(hardwarebarato(slug, {}), [])
        for html in (historico, '<script>' + vazio + '</script>', vazio + '<table data-slot="table"><tbody><tr><td>?</td></tr></tbody></table>'):
            with patch('requests.get', return_value=pagina(html)), self.assertRaises(ValueError):
                hardwarebarato(slug, {})

    def test_promobit_pausa_por_loja_e_retorna(self, sleep):
        import tempfile
        import sqlite3
        from garimpo.radar_auto import Radar
        with tempfile.TemporaryDirectory() as tmp:
            path = tmp + '/radar.db'
            cfg = dict(ativo=True, intervalo_minutos=15, buscas=[
                dict(loja=loja, termo=t)
                for loja in ('pichau', 'terabyte') for t in ('ssd', 'gpu')])
            radar = Radar(cfg, path, {})
            falha = requests.HTTPError(response=pagina('', 403))
            with patch('garimpo.descoberta._pagina_promobit', side_effect=[falha, [], [], [], []]) as get, \
                    patch('time.monotonic', return_value=100) as hora:
                radar.rodada(simular=True)
                hora.return_value += 900
                radar.rodada(simular=True)
                self.assertEqual([a.args[0] for a in get.call_args_list], ['pichau','terabyte','terabyte'])
                db = sqlite3.connect(path)
                self.addCleanup(db.close)
                self.assertEqual(db.execute('select sum(falhas) from radar_saude').fetchone()[0], 2)
                hora.return_value += 900
                radar.rodada(simular=True)
                self.assertEqual(get.call_count, 5)
                self.assertEqual(db.execute('select sum(falhas) from radar_saude').fetchone()[0], 0)

    def test_saude_identifica_consulta_desativada_sem_apagar(self, sleep):
        for _ in range(2):
            self.g.db.registrar_saude('ssd', 'kabum', 'erro', 'HTTP 503')
        with patch('builtins.print') as out:
            self.g.print_saude()
        self.assertIn('0 falhas recorrentes', str(out.call_args_list))
        self.assertIn('Inativa | Direto | kabum / ssd', str(out.call_args_list))
        self.assertEqual(self.g.db.saude()[0]['consecutivas'], 2)

    def test_saude_radar_inativo(self, sleep):
        from garimpo.radar_auto import AUTO, SCHEMA, registrar_saude
        db = self.g.db.conn
        db.executescript(SCHEMA + AUTO)
        for _ in range(2):
            registrar_saude(db, '["Zoom", "magalu", "antigo", null, null]', erro='HTTP 503')
        self.g.radar.ativo = False
        with patch('builtins.print') as out:
            self.g.print_saude()
        self.assertIn('0 falhas recorrentes', str(out.call_args_list))
        self.assertIn('Inativa | Radar | Zoom/magalu', str(out.call_args_list))
