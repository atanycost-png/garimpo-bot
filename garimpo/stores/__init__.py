from . import kabum, pichau
from .vtex import VtexStore

# Uma loja nova = um objeto/módulo com fetch(session, termo, max_pages) -> list[Offer]
# (e, opcionalmente, fetch_product(session, codigo))
STORES = {
    "kabum": kabum,
    "pichau": pichau,  # costuma bloquear servidores (Cloudflare 403)
    "waz": VtexStore("waz", "https://www.waz.com.br"),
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
