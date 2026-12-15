import unittest
from threading import Barrier
from unittest.mock import Mock, patch

from garimpo.__main__ import Garimpo
from garimpo.models import Offer, Product


class Paralelo(unittest.TestCase):
    def setUp(self):
        self.g = Garimpo('config.example.yaml', ':memory:')
        self.addCleanup(self.g.db.conn.close)
        self.addCleanup(self.g.session.close)
        self.g.geral = {'lojas_simultaneas': 2}
        self.p = Product('ssd', 'SSD', ['ssd'], buscas={'a': ['1', '2'], 'b': ['3']})
        self.mods = {nome: Mock() for nome in self.p.buscas}
        for alvo in (patch('time.sleep'), patch('garimpo.__main__.get_store', side_effect=self.mods.get)):
            alvo.start()
            self.addCleanup(alvo.stop)

    def test_sessoes_e_ordem(self):
        barreira = Barrier(2, timeout=1)
        chamadas = []

        def fetch(sessao, termo, **kw):
            chamadas.append((termo, sessao))
            if termo != '2':
                barreira.wait()
            loja = 'b' if termo == '3' else 'a'
            return [Offer(loja, termo, 'SSD', '', '?', False, 100, 100, True)]

        for mod in self.mods.values():
            mod.fetch.side_effect = fetch
        self.assertEqual([o.code for o in self.g.coletar(self.p)], ['1', '2', '3'])
        self.assertEqual(chamadas[-1][0], '2')
        sessoes = dict(chamadas)
        self.assertIs(sessoes['1'], sessoes['2'])
        self.assertIsNot(sessoes['1'], sessoes['3'])

    def test_tres_lojas_e_retorno_sequencial(self):
        self.p.buscas.update({'c': ['4']})
        self.mods['c'] = Mock()
        self.g.geral['lojas_simultaneas'] = 3
        barreira = Barrier(3, timeout=2)

        def consultar(sessao, termo, **kw):
            if termo != '2':
                barreira.wait()
            return []

        for mod in self.mods.values():
            mod.fetch.side_effect = consultar
        self.g.coletar(self.p)
        self.assertEqual(self.g.lojas_ok, set(self.mods))
        self.g.geral.clear()
        for mod in self.mods.values():
            mod.fetch.side_effect = None
            mod.fetch.return_value = []
        self.g.coletar(self.p)
        for mod in self.mods.values():
            self.assertIs(mod.fetch.call_args.args[0], self.g.session)

    def test_bloqueio_interrompe_so_a_loja(self):
        self.mods['a'].fetch.side_effect = ValueError('falha')
        self.mods['b'].fetch.return_value = []
        with patch('garimpo.__main__.is_block', return_value=True):
            self.g.coletar(self.p)
        self.assertEqual(self.mods['a'].fetch.call_count, 1)
        self.assertEqual(self.g.lojas_ok, {'b'})
