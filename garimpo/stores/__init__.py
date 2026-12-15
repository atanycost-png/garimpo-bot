from typing import Any

from . import fgtec, itxgamer, kabum, patoloco, pichau
from .catalogo import Amazon, Powertec
from .dooca import DoocaStore
from .fbits import FbitsStore
from .linx import LinxStore
from .nuvemshop import NuvemshopStore
from .hardstore import Hardstore
from .tray import Tray
from .vtex import VtexStore, Waz

# Uma loja nova = um objeto/módulo com fetch(session, termo, max_pages) -> list[Offer]
# (e, opcionalmente, fetch_product(session, codigo))
STORES: dict[str, Any] = {
    "hardstore": Hardstore(),
    "ciapc": Tray("ciapc", "CiaPC", "ppqeeyus"),
    "mainfostore": Tray("mainfostore", "MA Infostore", "6fhpdcrl"),
    "powertec": Powertec("powertec", "Powertec Gaming", "powertecgaming.com.br",
                         "/catalogsearch/result/?q={q}", "form.product-item, div.product-item"),
    "amazon": Amazon("amazon", "Amazon", "www.amazon.com.br",
                       "/s?k={q}", '[data-component-type="s-search-result"]'),
    "kabum": kabum,
    "patoloco": patoloco,
    "itxgamer": itxgamer,
    "inpower": LinxStore("inpower", "https://www.inpower.com.br", "Inpower"),
    "microgem": FbitsStore("microgem", "https://www.microgem.com.br", "Microgem"),
    "guerradigital": NuvemshopStore("guerradigital", "https://www.guerradigital.com.br", "Guerra Digital"),
    "fgtec": fgtec,
    "pichau": pichau,  # costuma bloquear servidores (Cloudflare 403)
    "waz": Waz("waz", "https://www.waz.com.br"),
    "alligator": DoocaStore("alligator", "https://www.alligatorshop.com.br", "Alligator Shop"),
    "enifler": DoocaStore("enifler", "https://www.enifler.com.br", "Enifler"),  # só informa o PIX
}


def get_store(nome: str):
    """Loja registrada, ou qualquer loja VTEX via "vtex:dominio.com.br"."""
    if nome in STORES:
        return STORES[nome]
    if nome.startswith("vtex:"):
        dominio = nome.split(":", 1)[1]
        STORES[nome] = VtexStore(nome, dominio)
        return STORES[nome]
    return None