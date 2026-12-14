import os
import runpy
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


class Homologacao(unittest.TestCase):
    def setUp(self):
        self.h = runpy.run_path('scripts/homologacao.py')

    def test_destino(self):
        verificar = self.h['destino']
        for valor in ('', '0', '123', '-200', '-300', '@canal', ' -400'):
            with self.assertRaises(ValueError):
                verificar(valor, ['-200', '-300'])
        self.assertEqual(verificar('-400', ['-200', '-300']), '-400')
        validar = self.h['validar_grupo']
        grupo = dict(id=-400, type='supergroup', title='Garimpo Teste')
        validar(grupo, '-400', 2)
        for extra in [dict(username='publico'), dict(id=-401), dict(title='Outro'), dict(type='channel')]:
            with self.assertRaises(ValueError):
                validar({**grupo, **extra}, '-400', 2)
        with self.assertRaises(ValueError):
            validar(grupo, '-400', 3)

    def test_rodada_isolada(self):
        from garimpo.descoberta import Candidato
        from garimpo.models import Offer
        from garimpo.__main__ import Garimpo
        from garimpo.telegram import Telegram
        item = Candidato('pichau','Hardware Barato','1','Intel Core i5-12400F BX8071512400F',850,'https://example.org')
        oferta = Offer('kabum','1',item.titulo,item.link,'Loja',True,900,950,True)
        def loop(g):
            g.radar.rodada()
            g.rodada()
            g.radar.rodada()
            g.rodada()
            raise self.h['Fim']
        with (tempfile.TemporaryDirectory() as tmp,
              patch.dict(os.environ, {}, clear=True),
              patch.object(Garimpo, 'loop', loop),
              patch.object(Garimpo, 'coletar', return_value=[oferta]),
              patch('garimpo.descoberta.hardwarebarato', return_value=[item]),
              patch.object(Telegram, 'send', autospec=True, return_value=True) as send,
              patch('signal.alarm'), patch('signal.signal')):
            self.h['rodar'](Path(tmp), 'dummy', '-400', '00:00')
            self.assertEqual(send.call_count, 3)
            self.assertTrue(all(c.args[0].chat_id == '-400' for c in send.call_args_list))
            self.assertTrue(all('[TESTE 24H]' in c.args[1] for c in send.call_args_list))
            self.assertTrue(any('Resumo do Garimpo' in c.args[1] for c in send.call_args_list))
