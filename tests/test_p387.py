import json
import unittest
from datetime import datetime, timedelta
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from garimpo import descoberta as d, regras_radar as regras
from garimpo.models import Product


class Comparadores(unittest.TestCase):
    def setUp(self):
        self.filtro = Product('gpu', 'RTX', [], gpu='RTX 5060 Ti', vram_gb=16)
        self.agora = datetime.now(ZoneInfo('America/Sao_Paulo'))
        self.card = """<article><a href="/produto/cms9d2q7943xdlg1ekfem3x5f">RTX 5060 Ti 16GB</a>
        <span class="store-logo-tile" title="Cia PC"></span><p>A partir de</p><p>R$ 5.073,00</p>
        <p>Parcelado: R$ 6.390,96 (com juros)</p><p>Disponível no momento</p>
        <p>Coletado em {data}</p><p>Mín. 90 dias: R$ 4.398,50</p></article>"""

    def consultar(self, fonte, *paginas):
        respostas = [Mock(status_code=200, text=html) for html in paginas]
        with patch('requests.get', side_effect=respostas) as get:
            itens, fim = d.consultar(fonte, fonte.lower(), 'rtx 5060 ti', {}, self.filtro)
        self.assertFalse(fim)
        self.assertEqual(get.call_count, len(paginas))
        return itens

    def test_setup_preco_atual_e_id(self):
        html = self.card.format(data=self.agora.strftime('%d/%m/%Y às %H:%M'))
        item, = self.consultar('SetupBarato', html + html)
        self.assertEqual((item.preco, item.loja, item.codigo), (5073, 'ciapc', 'cms9d2q7943xdlg1ekfem3x5f'))
        self.assertIsNone(item.publicado)

    def test_setup_disponibilidade_contraditoria(self):
        card = self.card.format(data=self.agora.strftime('%d/%m/%Y às %H:%M'))
        conflito = card.replace('</article>', '<p>Indisponível no momento</p></article>')
        for html in (conflito, card + conflito, conflito + card):
            with self.subTest(html=html):
                self.assertEqual(self.consultar('SetupBarato', html), [])

    def test_setup_conflito_nao_depende_da_ordem_nem_afeta_outra_loja(self):
        card = self.card.format(data=self.agora.strftime('%d/%m/%Y às %H:%M'))
        outro = card.replace('5.073', '4.000')
        controle = card.replace('Cia PC', 'Loja B')
        for html in (card + outro, outro + card, card + outro + card):
            with self.subTest(html=html):
                itens = self.consultar('SetupBarato', html + controle)
                self.assertEqual([(i.loja, i.preco) for i in itens], [('lojab', 5073)])

    def test_setup_falha_fechada(self):
        for horas in (-26, 2):
            html = self.card.format(data=(self.agora + timedelta(hours=horas)).strftime('%d/%m/%Y às %H:%M'))
            self.assertEqual(self.consultar('SetupBarato', html), [])
        for html in ['<html>Verificação</html>', self.card.replace('/produto/', 'https://outro/produto/')]:
            with self.assertRaises(ValueError):
                self.consultar('SetupBarato', html)

    def promo(self):
        path = '/produtos/placa-de-video/modelo/a0j4png6/gainward-rtx-5060-ti-16gb'
        nome = 'Gainward RTX 5060 Ti 16GB'
        busca = f'<a href="{path}"><h3>{nome}</h3><div>R$ 5.699,90</div> ou R$ 6.705,76 parcelado Ver Ofertas</a>'
        produto = {'@type':'Product', 'name':nome, 'url':'https://promotech.app.br'+path,
                   'offers':{'@type':'AggregateOffer','priceCurrency':'BRL','lowPrice':5699.9,
                             'availability':'https://schema.org/InStock','offerCount':2}}
        detalhe = '<script type="application/ld+json">'+json.dumps(produto)+'</script>'
        return busca, detalhe+'<div>R$ 5.699,90<p>À vista • Aeroluz</p></div>'

    def test_promo_um_modelo_apos_vram(self):
        busca, detalhe = self.promo()
        errada = busca.replace('16GB','8GB').replace('5.699','2.000')
        item, = self.consultar('Promotech', errada+busca, detalhe)
        self.assertEqual((item.loja,item.preco,item.codigo), ('aeroluz',5699.9,'a0j4png6'))

    def test_promo_exige_confirmacao(self):
        busca, detalhe = self.promo()
        for antigo, novo in [('BRL','USD'), ('5699.9','4000'), ('À vista','Parcelado'), ('a0j4png6','outra')]:
            with self.assertRaises(ValueError):
                self.consultar('Promotech', busca, detalhe.replace(antigo,novo))

    def test_fontes_opcionais(self):
        self.assertFalse({'Promotech','SetupBarato'} & {f for f, _ in d.fontes('todas')})
        grupos = regras.consultas([{'termo':'ssd','fontes':['setupbarato','promotech']}])
        self.assertEqual({k[0] for k in grupos}, {'Promotech','SetupBarato'})

    def test_pausa_so_comparador_afetado(self):
        import tempfile
        import requests
        from garimpo.radar_auto import Radar
        regras = [{'termo': t, 'fontes': ['promotech', 'setupbarato']} for t in ('ssd','memoria')]
        with tempfile.TemporaryDirectory() as pasta:
            radar = Radar({'ativo': True, 'buscas': regras}, pasta+'/r.db', {})
            def consultar(fonte, *args, **kw):
                if fonte == 'Promotech':
                    raise requests.HTTPError(response=Mock(status_code=429))
                return [], set()
            with patch.object(d, 'consultar', side_effect=consultar) as consulta:
                radar.rodada(simular=True)
                radar.rodada(simular=True)
                nomes = [c.args[0] for c in consulta.call_args_list]
                self.assertEqual(nomes.count('SetupBarato'), 4)
                self.assertEqual(nomes.count('Promotech'), 1)

    def test_primeira_silenciosa_e_queda_uma_vez(self):
        import tempfile
        from garimpo.radar_auto import Radar
        regra = {'termo': 'rtx 5060 ti', 'fontes': ['setupbarato'], 'teto': 5000}
        html = self.card.format(data=self.agora.strftime('%d/%m/%Y às %H:%M'))
        with tempfile.TemporaryDirectory() as pasta, patch('requests.get') as get, \
                patch('garimpo.radar_auto.Telegram.send', return_value=True) as send:
            cfg = {'ativo': True, 'buscas': [regra]}
            radar = Radar(cfg, pasta+'/r.db', {})
            get.return_value = Mock(status_code=200, text=html)
            radar.rodada()
            send.assert_not_called()
            get.return_value.text = html.replace('5.073,00', '4.899,00')
            radar.rodada()
            Radar(cfg, pasta+'/r.db', {}).rodada()
            send.assert_called_once()
            self.assertIn('SetupBarato', send.call_args.args[0])
            self.assertIn('4.899,00', send.call_args.args[0])
