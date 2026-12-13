from . import fgtec, itxgamer, kabum, patoloco, pichau
from .dooca import DoocaStore
from .fbits import FbitsStore
from .linx import LinxStore
from .nuvemshop import NuvemshopStore
from .vtex import VtexStore

# Uma loja nova = um objeto/módulo com fetch(session, termo, max_pages) -> list[Offer]
# (e, opcionalmente, fetch_product(session, codigo))
STORES = {
    "kabum": kabum,
    "patoloco": patoloco,
    "itxgamer": itxgamer,
    "inpower": LinxStore("inpower", "https://www.inpower.com.br", "Inpower"),
    "microgem": FbitsStore("microgem", "https://www.microgem.com.br", "Microgem"),
    "guerradigital": NuvemshopStore("guerradigital", "https://www.guerradigital.com.br", "Guerra Digital"),
    "fgtec": fgtec,
    "pichau": pichau,  # costuma bloquear servidores (Cloudflare 403)
    "waz": VtexStore("waz", "https://www.waz.com.br"),
    "alligator": DoocaStore("alligator", "https://www.alligatorshop.com.br", "Alligator Shop"),
    "enifler": DoocaStore("enifler", "https://www.enifler.com.br", "Enifler"),  # só informa o PIX
}


def get_store(nome: str):
    """Loja registrada, ou qualquer loja VTEX via "vtex:dominio.com.br"."""
    if nome in STORES:
        return STORES[nome]
    if nome.startswith("vtex:"):
        dominio = nome.split(":", 1)[1]
        STORES[nome] = VtexStore(dominio, dominio)
        return STORES[nome]
    return None
