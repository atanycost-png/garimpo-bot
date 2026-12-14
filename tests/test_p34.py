import hashlib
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
        g.coletar = self.coletar = Mock(return_value=[self.o])
        g.tg.send = self.send = Mock(return_value=True)

    def test_recusa(self):
        g = self.g
        self.send.side_effect = [False, True]
        g.rodada()
        self.assertFalse(g.db.alerted_items('cpu'))
        g.rodada()
        g.rodada()
        self.assertEqual(self.send.call_count, 2)

    def test_sigilo(self):
        sess = Mock()
        sess.post.side_effect = requests.ConnectionError('/botMARCADOR/sendMessage')
        with self.assertLogs('garimpo.telegram') as logs:
            self.assertFalse(Telegram(sess, 'MARCADOR', 'chat').send('ok'))
        self.assertNotIn('MARCADOR', str(logs.output))

    def test_quedas_independentes(self):
        g = self.g
        g.rodada()
        self.coletar.return_value = [replace(self.o, price_avista=70)]
        g.rodada()
        self.assertEqual(self.send.call_count, 2)
        self.coletar.return_value = [replace(self.o, price_avista=70, price_parcelado=110)]
        g.rodada()
        self.assertEqual(self.send.call_count, 2)
        g.produtos[0].alvo_parcelado = 115
        g.rodada()
        g.rodada()
        self.assertEqual(self.send.call_count, 3)
        self.coletar.return_value = [replace(self.o, price_avista=70, price_parcelado=105)]
        g.rodada()
        self.assertEqual(self.send.call_count, 4)

    def test_legado(self):
        g = self.g
        g.db.save('cpu', [self.o])
        g.db.mark_alert('cpu', self.o, 'alvo', 120)
        g.rodada()
        self.send.assert_not_called()
        self.coletar.return_value = [replace(self.o, price_avista=70)]
        g.rodada()
        self.send.assert_called_once()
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
    @patch('garimpo.descoberta._pagina_promobit', return_value=[])
    def test_cache_por_rodada(self, pagina):
        radar_auto = Radar(dict(ativo=True, buscas=[dict(termo=t, fontes=['promobit'])
                           for t in ['ssd', 'mouse']]), self.path, {})
        radar_auto.rodada()
        self.assertEqual(pagina.call_count, 4)
        pagina.side_effect = requests.Timeout('rede')
        radar_auto.rodada()
        self.assertEqual(pagina.call_count, 8)
        self.assertEqual(self.g.db.conn.execute('select count(*) from radar_saude where falhas=1').fetchone()[0], 8)

    def test_resumo_parcial(self):
        g = self.g
        g.geral['resumo_diario'] = '00:00'
        partes = ['a' * 3000, 'b' * 3000, 'c' * 3000]
        g.montar_resumo = Mock(return_value='\n'.join(partes))
        self.send.side_effect = [True, False, True, True]
        g.talvez_resumo()
        self.assertFalse(g.db.get_meta('ultimo_resumo'))
        g.montar_resumo.return_value = 'mudou'
        g.talvez_resumo()
        self.assertTrue(g.db.get_meta('ultimo_resumo'))
        self.assertEqual([c.args[0] for c in self.send.call_args_list], [partes[0], partes[1], partes[1], partes[2]])

    def test_linha_longa(self):
        import html
        linha = '<b>' + '&amp;' * 4500 + '</b>'
        partes = Telegram.partes(linha)
        self.assertTrue(all(len(p) <= 4000 for p in partes))
        self.assertEqual(''.join(html.unescape(p) for p in partes), '&' * 4500)

    def test_reserva_por_bloco(self):
        cfg = dict(ativo=True, avisar_primeira_rodada=True, buscas=[dict(termo='ssd', loja='magalu')])
        itens = [d.Candidato('magalu', 'Zoom', str(i), 'SSD', 100+i, 'https://example.org') for i in range(2)]
        reservas = []
        def enviar(texto):
            reservas.append(self.g.db.conn.execute('select count(*) from radar_pendentes where reserva>0').fetchone()[0])
            return True
        with patch('garimpo.descoberta.magalu', return_value=itens), patch.object(Telegram,'send',side_effect=enviar):
            Radar(cfg, self.path, {}).rodada()
        self.assertEqual(reservas, [1, 1])
    def test_confirmacao_api(self):
        sess = Mock()
        resp = sess.post.return_value
        resp.status_code = 200
        tg = Telegram(sess, 'fake', 'teste')
        resp.json.return_value = {'ok': False}
        self.assertFalse(tg.send('teste'))
        resp.json.side_effect = ValueError('json')
        self.assertFalse(tg.send('teste'))
        resp.json.side_effect = None
        resp.json.return_value = {'ok': True}
        self.assertTrue(tg.send('teste'))

    def test_reserva_expirada_e_falha_parcial(self):
        cfg = dict(ativo=True, avisar_primeira_rodada=True, buscas=[dict(termo='ssd', loja='magalu')])
        itens = [d.Candidato('magalu', 'Zoom', str(i), 'SSD', 100+i, 'https://example.org') for i in range(2)]
        db = self.g.db.conn
        with patch('garimpo.descoberta.magalu', return_value=itens), patch.object(Telegram,'send',side_effect=[True, False, True]) as send:
            Radar(cfg, self.path, {}).rodada()
            self.assertEqual(db.execute('select count(*) from radar_pendentes').fetchone()[0], 1)
            with db:
                db.execute('update radar_pendentes set reserva=4000000000')
            Radar(cfg, self.path, {}).rodada()
            self.assertEqual(send.call_count, 2)
            with db:
                db.execute('update radar_pendentes set reserva=1')
            Radar(cfg, self.path, {}).rodada()
            self.assertEqual(send.call_count, 3)
            self.assertEqual(db.execute('select count(notificado_em) from radar_eventos').fetchone()[0], 2)