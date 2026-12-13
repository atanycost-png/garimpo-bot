from . import gpubipolar, kabum, pichau

# Uma loja nova = um módulo com fetch(session, termo, max_pages) -> list[Offer]
# (e, opcionalmente, fetch_product(session, codigo))
STORES = {
    "kabum": kabum,
    "pichau": pichau,          # bloqueia servidores (Cloudflare 403) em muitas redes
    "gpubipolar": gpubipolar,  # planilha pública: placas de vídeo de ~19 lojas
}
