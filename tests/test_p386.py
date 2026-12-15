import unittest
from scripts.teste_p386 import titulos, ibyte


class Sondagem(unittest.TestCase):
    def test_sem_duplicar_links_ou_incluir_menu(self):
        html = b'''<a href="/products/menu">Menu</a><main><div class="card-wrapper">
        <a href="/products/ssd?x=1"></a><h3><a href="/products/ssd">SSD exemplo</a></h3>
        <a href="https://outro.com/products/abc">Externo</a></div></main>'''
        self.assertEqual(titulos(html), ['SSD exemplo'])

    def test_titulo_independente_de_estoque(self):
        from garimpo.models import Product
        p = Product('ssd', 'SSD', ['ssd'], excluir=['kit'])
        self.assertTrue(p.matches_title('SSD NVMe'))
        self.assertFalse(p.matches_title('Kit SSD'))

    def test_sem_estoque_ou_sem_preco(self):
        for qtd, preco in [(0, 100), (3, 0)]:
            co = dict(IsAvailable=True, AvailableQuantity=qtd, Price=preco)
            item = dict(nameComplete='SSD', sellers=[dict(commertialOffer=co)])
            self.assertEqual(ibyte([dict(items=[item])]), [])
