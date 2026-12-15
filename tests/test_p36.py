import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import Mock, patch

from garimpo import descoberta as d
from garimpo.stores import get_store
from garimpo.stores.catalogo import FalhaPagina
from garimpo.models import Limits, faixas


def pagina(html):
    return Mock(content=html.encode(), text=html, status_code=200)


def vitrine(loja, extra='', fim=''):
    return f"""<section class="showcase-catalog"><div class="product" data-ga4-id="123">
    <a class="product-info" href="https://www.{loja}.com.br/gpu/rtx"><div class="product-name">RTX 5060 Ti 16GB</div></a>
    <div class="product-price"><div class="display-cash"><span class="current-price">R$ 4.999,00</span>
    <span class="old-price">R$ 6.299,00</span>12x de R$ 481,94 com juros {extra}</div></div>
    </div></section>{fim}"""


class Tray(unittest.TestCase):
    def test_boleto_e_preco_anunciado_sem_cartao(self):
        for loja, extra, valor in [('ciapc', '<span class="preco-avista">R$ 4.700<span>,<b>30</b></span></span><button class="btn-comprar">Comprar</button>', 4700.30),
                                   ('mainfostore', '<span class="ma-chip--stock">Pronta entrega</span>', 4999)]:
            store = get_store(loja)
            self.assertIsNotNone(store)
            session = Mock()
            session.get.return_value = pagina(vitrine(loja, extra))
            item, = store.fetch(session, 'rtx 5060 ti')
            self.assertEqual((item.code, item.price_avista, item.so_pix), ('123', valor, True))
            self.assertEqual(faixas(item, Limits(teto_parcelado=6000)), {})
            self.assertIn('palavra_busca=rtx+5060+ti', session.get.call_args.args[0])

    def test_paginacao_e_falha_parcial(self):
        session = Mock()
        card = vitrine('mainfostore', '<span class="ma-chip--stock">Pronta entrega</span>',
                       '<a href="https://www.mainfostore.com.br/loja/busca.php?loja=6fhpdcrl&amp;palavra_busca=rtx&amp;pg=2">2</a>')
        session.get.side_effect = [pagina(card), pagina('login')]
        with self.assertRaises(FalhaPagina) as erro:
            get_store('mainfostore').fetch(session, 'rtx', delay=0)
        self.assertEqual(len(erro.exception.ofertas), 1)
        self.assertIn('página 2', str(erro.exception))

    def test_vazio_estoque_e_dominio(self):
        session = Mock()
        store = get_store('mainfostore')
        for html in ['<meta charset="utf-8"><h1>Desculpe, não encontramos o produto pesquisado</h1>',
                     vitrine('mainfostore', 'Esse acabou')]:
            session.get.return_value = pagina(html)
            self.assertEqual(store.fetch(session, 'rtx'), [])
        for html in ['sem estrutura', vitrine('mainfostore'), vitrine('outra', '<span class="ma-chip--stock">Pronta entrega</span>')]:
            session.get.return_value = pagina(html)
            with self.assertRaises(FalhaPagina):
                store.fetch(session, 'rtx')

    def test_redirecionamento_so_vazio_conhecido(self):
        loja = get_store('ciapc')
        session = Mock()
        for destino in ('/login', 'https://outro.com/sem-resultados-na-busca', '/sem-resultados-na-busca'):
            session.get.return_value = Mock(status_code=302, headers={'Location': destino})
            if destino == '/sem-resultados-na-busca':
                self.assertEqual(loja.fetch(session, 'peerless assassin'), [])
            else:
                with self.assertRaises(FalhaPagina):
                    loja.fetch(session, 'peerless assassin')
        self.assertEqual(session.get.call_count, 3)


def anuncio(horas=1, estado='', loja='Mercado Livre', codigo='123', nome='Monitor LG', preco='1.299,90'):
    data = (datetime.now(timezone.utc) - timedelta(hours=horas)).isoformat()
    return f"""<article class="oferta-card {estado}"><time datetime="{data}"></time>
        <div class="oferta-card-store-badge" title="{loja}"></div>
        <h3 class="oferta-card-title"><a href="https://boletando.com/monitor-lg/?oferta={codigo}">{nome}</a></h3>
        <span class="oferta-card-price">R$ <b>{preco}</b></span>
        <button data-coupon="TELA10"></button></article>"""


@patch('garimpo.descoberta.requests.get')
class Boletando(unittest.TestCase):
    def test_fonte_somente_por_opcao(self, get):
        self.assertNotIn(('Boletando', 'boletando'), d.fontes('todas'))
        self.assertEqual(d.fontes('boletando'), [('Boletando', 'boletando')])
        get.return_value = pagina(anuncio() * 2 + anuncio(100, codigo='2') + anuncio(-2, codigo='3')
                                   + anuncio(estado='expired', codigo='4') + anuncio(nome='Mouse', codigo='5')
                                   + anuncio(codigo='6').replace('boletando.com/', 'boletando.com.evil/'))
        itens, fim = d.consultar('Boletando', 'boletando', 'monitor', {}, d.Product('x', 'x', []))
        self.assertEqual(fim, {('Boletando', 'mercadolivre', '4')})
        item, = itens
        self.assertEqual((item.loja, item.fonte, item.codigo, item.preco, item.cupom),
                         ('mercadolivre', 'Boletando', '123', 1299.9, 'TELA10'))
        self.assertEqual(item.link, 'https://boletando.com/monitor-lg/?oferta=123')

    def test_vazio_explicito_e_layout(self, get):
        self.assertIn(('Boletando', 'boletando'), d.fontes('boletando'))
        for html in ('<title>Verificação</title>', '<article class="oferta-card">?</article>', anuncio(preco='10x de 50,00')):
            get.return_value = pagina(html)
            with self.assertRaises(ValueError):
                d.boletando('monitor', {}, set())
        get.return_value = pagina('<h1>Resultados da busca: monitor</h1><p>Nenhuma oferta encontrada.</p>')
        self.assertEqual(d.boletando('monitor', {}, set()), [])
    def test_radar_persistencia_cupom_e_fim(self, get):
        import tempfile
        import sqlite3
        from contextlib import closing
        from garimpo.radar_auto import Radar
        from garimpo.regras_radar import consultas
        regras = [dict(termo='monitor', fontes=['boletando'], teto=1300)]
        self.assertEqual([k[:2] for k in consultas(regras)], [('Boletando', 'boletando')])
        with tempfile.TemporaryDirectory() as tmp:
            path = tmp + '/teste.db'
            radar = Radar(dict(ativo=True, buscas=regras), path, {})
            with patch('garimpo.telegram.Telegram.send') as send:
                for html in (anuncio(), anuncio(), anuncio().replace('TELA10', 'TELA20'), anuncio(estado='expired')):
                    get.return_value = pagina(html)
                    radar.rodada(simular=True)
                send.assert_not_called()
            with closing(sqlite3.connect(path)) as db:
                self.assertEqual(db.execute('select tipo from radar_eventos order by id').fetchall(),
                                 [('nova',), ('cupom',), ('encerrada',)])
                self.assertEqual(db.execute('select count(*) from radar_ofertas').fetchone()[0], 1)
