import unittest
from dataclasses import replace
from unittest.mock import Mock, patch

from garimpo.__main__ import Garimpo
from garimpo.models import Product, Offer
from garimpo.stores.catalogo import ErroCatalogo


class Detalhes(unittest.TestCase):
    def setUp(self):
        self.g = Garimpo('config.example.yaml', ':memory:')
        self.addCleanup(self.g.db.conn.close)
        self.addCleanup(self.g.session.close)
        self.g.tg = Mock()
        self.g.geral = {'amazon_detalhes': True}
        self.p = Product('ssd', 'SSD', ['ssd'], buscas={'amazon': ['ssd']}, teto_parcelado=120)
        self.g.produtos = [self.p]
        self.x = Offer('amazon', 'B012345678', 'SSD', '', '?', False, 100, 100, True, so_pix=True)
        self.d = replace(self.x, seller='Loja', price_parcelado=110, so_pix=False)
        self.mod = Mock()
        self.mod.fetch.return_value = [replace(self.x, code='B012345679', price_avista=140), self.x,
                                       replace(self.x, name='mouse', code='B012345680', price_avista=10)]
        self.mod.fetch_product.return_value = [self.d]
        for mock in (patch('time.sleep'), patch('garimpo.__main__.get_store', return_value=self.mod)):
            mock.start()
            self.addCleanup(mock.stop)

    def test_mais_barata_sem_cache_de_preco(self):
        with patch('time.time', return_value=2000000000) as clock:
            self.assertIn(self.d, self.g.coletar(self.p))
            self.mod.fetch_product.assert_called_once_with(self.g.session, self.x.code)
            clock.return_value += 899
            self.assertIn(self.x, self.g.coletar(self.p))
            clock.return_value += 1
            self.assertIn(self.d, self.g.coletar(self.p))
            self.assertEqual(self.mod.fetch.call_count, 3)
            self.assertEqual(self.mod.fetch_product.call_count, 2)

    def test_falha_nao_apaga_busca_nem_repete_consulta(self):
        self.mod.fetch_product.side_effect = ErroCatalogo('preço ou estoque não confirmado')
        for _ in range(2):
            self.assertIn(self.x, self.g.coletar(self.p))
        self.mod.fetch_product.assert_called_once()

    def test_esgotado_ou_vendedor_bloqueado(self):
        self.mod.fetch_product.return_value = []
        self.assertNotIn(self.x, self.g.coletar(self.p))
        self.p.key = 'outra'
        self.p.vendedores_bloqueados = ['loja']
        self.mod.fetch_product.return_value = [self.d]
        self.assertEqual(len(self.g.coletar(self.p)), 1)

    def test_opcional(self):
        self.g.geral.clear()
        self.g.coletar(self.p)
        self.mod.fetch_product.assert_not_called()

    def test_sem_realerta_de_cartao_entre_detalhes(self):
        self.g.tg.send.return_value = True
        with patch('time.time', return_value=2000000000) as clock:
            for salto in (0, 180, 720):
                clock.return_value += salto
                self.g.rodada()
        self.g.tg.send.assert_called_once()

    def test_url_fixa_nao_duplica(self):
        self.p.codigos = {'amazon': [self.x.code]}
        self.g.coletar(self.p)
        self.mod.fetch_product.assert_called_once()

    def test_bloqueio_respeita_pausa(self):
        self.mod.fetch_product.side_effect = ErroCatalogo('página bloqueada')
        self.assertIn(self.x, self.g.coletar(self.p))
        self.assertEqual(self.g.coletar(self.p), [])
        self.mod.fetch.assert_called_once()

    def test_falha_parcial_nao_dispara_detalhe(self):
        from garimpo.stores.catalogo import FalhaPagina
        self.mod.fetch.side_effect = FalhaPagina(2, ErroCatalogo('incompleta'), [self.x])
        self.assertEqual(self.g.coletar(self.p), [self.x])
        self.mod.fetch_product.assert_not_called()
