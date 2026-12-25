import unittest
from unittest.mock import patch

from garimpo.__main__ import Garimpo, Product, Offer, ErroCatalogo, get_store


class Janela(unittest.TestCase):
    def test_direto_e_radar(self):
        from scripts.teste_p3810 import cadastro, CHAVE
        from garimpo.regras_radar import derivar, aceita
        cfg = cadastro()
        radar = cfg.pop('radar')
        produto = Product(CHAVE, **cfg)
        regra = derivar(produto, radar, True)
        self.assertIsNone(produto.teto_parcelado)
        self.assertIsNone(produto.teto_avista)
        self.assertNotIn('teto', regra)
        base = 'Ar-condicionado de janela 10.000 BTUs 127V'
        for nome in [base, 'Ar Condicionado Janela 10000BTU/h 127 V', 'Ar Condicionado Janela 10 mil BTUs 127 Volts']:
            self.assertTrue(produto.matches_title(nome) and aceita(regra, nome), nome)
        for nome in [base.replace('127V', '220 V'), base.replace('127V', '110V'),
                     base + ' / 220 Volts', base.replace('127V', '127/220V'),
                     base.replace('10.000', '12.000'), base.replace('10.000', '110000'),
                     base.replace('janela', 'split'), base.replace('127V', ''), 'Kit para ' + base,
                     base + ' portátil', base + ' 220V', 'Controle remoto para ' + base,
                     base + ' usado', 'Suporte para ' + base, base + ' 9000 BTUs']:
            self.assertFalse(produto.matches_title(nome) or aceita(regra, nome), nome)


class Estabilidade(unittest.TestCase):
    def setUp(self):
        self.g = Garimpo('config.example.yaml', ':memory:')
        self.addCleanup(self.g.session.close)
        self.addCleanup(self.g.db.conn.close)
        self.g.geral = {'amazon_detalhes': True}
        self.g.lojas_ok = {'amazon'}
        self.p = Product('ssd', 'SSD', ['SSD'], buscas={'amazon': ['ssd']})
        self.g.produtos = [self.p]

    def test_alterna_uma_vez_sem_aumentar_frequencia(self):
        itens = {('amazon', c): Offer('amazon', c, 'SSD', '', '', False, v, v, True)
                 for c, v in [('A', 90), ('B', 100)]}
        with patch.object(get_store('amazon'), 'fetch_product',
                          side_effect=ErroCatalogo('Amazon: estoque não confirmado')) as buscar:
            for t in [100, 200, 1000, 1900, 2800]:
                with patch('time.time', return_value=t):
                    self.g._detalhar_amazon(self.p, itens)
            self.assertEqual([c.args[1] for c in buscar.call_args_list], ['A', 'A', 'B', 'A'])
            self.assertEqual(len(itens), 2)

    def test_cobertura_incompleta(self):
        self.g.lojas_ok.clear()
        with patch.object(self.g, 'coletar', return_value=[]), patch.object(self.g, 'talvez_resumo'), \
                self.assertLogs('garimpo', level='INFO') as logs:
            self.g.rodada()
        self.assertIn('cobertura incompleta: amazon', ' '.join(logs.output))
