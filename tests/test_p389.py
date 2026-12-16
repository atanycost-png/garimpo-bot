import unittest
from unittest.mock import Mock

from scripts.teste_p389 import contar_diretas


class Diagnostico(unittest.TestCase):
    def test_separa_resumo_em_partes_saude_e_oferta(self):
        tg = Mock()
        g = Mock()
        g.talvez_resumo.side_effect = lambda: (tg.send('parte 1'), tg.send('parte 2'))
        g._ok.side_effect = lambda loja: tg.send('voltou')
        g._falhou.side_effect = lambda loja, erro: tg.send('falhou')

        def rodada():
            g._ok('a')
            g._falhou('b', ValueError())
            tg.send('oferta')
            g.talvez_resumo()

        g.rodada.side_effect = rodada
        self.assertEqual(contar_diretas(g, tg.send), (1, 2, 2))
