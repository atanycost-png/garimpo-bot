import unittest
from scripts.teste_p384 import analisar, destino


class Estrutura(unittest.TestCase):
    def test_estrutura_sem_dados_brutos(self):
        html = b'''<input value="privado"><script>var token="privado";</script>
        <section class="produto"><a href="/produto/123/ssd?token=privado">SSD</a>
        <span class="preco">R$ 199,90</span></section>'''
        dados = analisar(html, 'ssd')
        self.assertEqual(dados['ids_produto'], 1)
        self.assertEqual(dados['precos'], 1)
        self.assertNotIn('privado', str(dados))
        self.assertIn('section.produto', str(dados))

    def test_desafio_nao_e_vazio(self):
        self.assertTrue(analisar(b'<title>Just a moment...</title>', 'ssd')['verificacao'])
        self.assertFalse(analisar(b'<main>Carregando...</main>', 'ssd')['vazio_explicito'])

    def test_destino_sem_parametros(self):
        self.assertEqual(destino('https://www.mercadolivre.com.br/gz/account-verification?x=privado'), 'verificacao')
        self.assertEqual(destino('https://www.mercadolivre.com.br/login?next=privado'), 'login')
        self.assertEqual(destino('https://outro.com/login'), 'externo')
