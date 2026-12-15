import unittest
from scripts.perfil_p371 import Perfil


class Medicao(unittest.TestCase):
    def test_exclusivo_com_falha(self):
        p = Perfil(iter([0, 2, 5, 9]).__next__)
        with self.assertRaises(ValueError):
            with p.etapa('coleta'):
                with p.etapa('http'):
                    raise ValueError
        self.assertEqual(dict(p.tempos), {'coleta': 6, 'http': 3})
        self.assertFalse(p.pilha)
