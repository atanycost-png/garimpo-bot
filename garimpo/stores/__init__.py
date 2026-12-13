from . import kabum, pichau

# Uma loja nova = um módulo com fetch(session, termo, max_pages) -> list[Offer]
# (e, opcionalmente, fetch_product(session, codigo))
STORES = {
    "kabum": kabum,
    "pichau": pichau,
}
