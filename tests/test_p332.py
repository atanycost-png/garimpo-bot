import unittest
from garimpo.models import Product, Offer
from garimpo import descoberta, regras_radar


def combina(p, nome):
    return p.matches(Offer("loja", "1", nome, "", "", True, 100, 100, True))


class Hardware(unittest.TestCase):
    def test_cpu(self):
        p = Product("cpu", "AMD", [], cpu="Ryzen 7 5700X3D")
        self.assertTrue(combina(p, "Processador AMD Ryzen 7 5700X3D, AM4"))
        for titulo in ("Ryzen 7 5700X", "Ryzen 7 5700G", "Ryzen 7 5800X3D", "Kit upgrade Ryzen 7 5700X3D",
                       "PC Gamer Ryzen 7 5700X3D", "Cooler para Ryzen 7 5700X3D", "Ryzen 7 5700X3D / 5700X"):
            self.assertFalse(combina(p, titulo), titulo)
        for sufixo in ("K", "KF", "F", "", "KS"):
            p = Product("intel", "Intel", [], cpu="Core i7-14700" + sufixo)
            for outro in ("K", "KF", "F", "", "KS"):
                self.assertEqual(combina(p, "Intel Core i7 14700" + outro + " LGA 1700"), sufixo == outro)
        with self.assertRaises(ValueError):
            Product("x", "x", [], cpu="Ryzen")
    def test_ram(self):
        ram = dict(tipo="DDR4", capacidade_gb=32, frequencia=3200, modulos=2, formato="desktop")
        p = Product("ram", "RAM", [], ram=ram)
        for titulo in ("Kit 32GB (2x16GB) DDR4 3200MHz UDIMM", "Desktop DDR4-3200 2 x 16 GB"):
            self.assertTrue(combina(p, titulo), titulo)
        for titulo in ("1x32GB", "2x8GB", "32GB", "64GB 2x16GB", "2x16GB SO-DIMM", "2x16GB DDR5"):
            self.assertFalse(combina(p, titulo + " DDR4 3200 MHz desktop"), titulo)
        for titulo in ("2x16GB DDR4 3200", "2x16GB DDR4 2666 DIMM", "2x16GB DDR5 5200 desktop",
                       "2x16GB DDR4 3200 notebook", "Kit upgrade Ryzen 5 5500 2x16GB DDR4 3200 desktop"):
            self.assertFalse(combina(p, titulo), titulo)
        livre = Product("r", "r", [], ram=dict(tipo="DDR4", capacidade_gb=32))
        self.assertTrue(combina(livre, "32 GB DDR4"))
        self.assertTrue(combina(livre, "2x16GB DDR4 3200"))
        self.assertFalse(combina(livre, "PC Gamer 32GB DDR4"))
        self.assertFalse(combina(livre, "Memória 16GB / 32GB DDR4"))
        for errado in (dict(modulos=0), dict(tipo="DDR"), dict(capacidade_gb=True), dict(formato="abc")):
            with self.assertRaises(ValueError):
                Product("r", "r", [], ram=dict(ram, **errado))
    def test_heranca(self):
        for campos, slug, bom, ruim in [
            (dict(cpu="Ryzen 7 5700X3D"), "processadores/ryzen-7-5700x3d", "Ryzen 7 5700X3D", "Ryzen 7 5700X"),
            (dict(ram=dict(tipo="DDR4", capacidade_gb=8, frequencia=3200)), "memorias-ram/ddr4-8gb-3200", "8GB DDR4 3200", "8GB DDR4 2666")]:
            p = Product("p", "p", [], **campos)
            r = regras_radar.derivar(p, dict(ativo=True, fontes=["hardwarebarato"]), True)
            regras_radar.validar(r)
            self.assertEqual(next(iter(regras_radar.consultas([r])))[2], slug)
            self.assertTrue(regras_radar.aceita(r, bom))
            self.assertFalse(regras_radar.aceita(r, ruim))
    def test_link_ml(self):
        base = "https://www.mercadolivre.com.br/placa/p/MLB2101020742"
        url = base + "?pdp_filters=item_id%3AMLB7426398488&matt_d2id=abc#tracking_id=123"
        self.assertEqual(descoberta.limpar_ml(url), base + "?pdp_filters=item_id%3AMLB7426398488")
        self.assertEqual(descoberta.limpar_ml(base + "#wid=MLB7426398488&sid=x"), descoberta.limpar_ml(url))
        self.assertEqual(descoberta.limpar_ml(base + "?seller_id=123&tracking_id=x"), base + "?seller_id=123")
    def test_formatacao(self):
        from garimpo.radar_auto import rotulo
        from garimpo.telegram import quantidade
        self.assertEqual(quantidade(1, "dia"), "1 dia")
        self.assertEqual(quantidade(2, "oferta"), "2 ofertas")
        self.assertEqual(rotulo("Hardware Barato", "hardwarebarato", "rtx-5060-ti-16gb", "RTX 5060 Ti", 16),
                         "Hardware Barato | RTX 5060 Ti 16GB")
    def test_variantes_separadas(self):
        for base, variante in [("Ryzen 7 5700", "X3D"), ("Core i5-12400", "F")]:
            nome = base + " " + variante
            self.assertFalse(combina(Product("c", "c", [], cpu=base), nome))
            self.assertTrue(combina(Product("c", "c", [], cpu=base+variante), nome))
        p = Product("r", "r", [], ram=dict(tipo="DDR4", capacidade_gb=16))
        self.assertFalse(combina(p, "DDR4 16GB x 2"))
        self.assertFalse(combina(p, "Notebook Gamer 16GB DDR4"))
        self.assertTrue(combina(p, "Memória para notebook DDR4 16GB"))