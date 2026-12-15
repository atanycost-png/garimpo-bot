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
