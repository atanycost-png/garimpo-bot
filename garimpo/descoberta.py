"""Descoberta manual em agregadores. Não produz Offer nem alimenta o monitor."""
import json
import math
import re
import unicodedata
from datetime import datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup


PROMOBIT = {
    "terabyte": ("terabyteshop", "terabyteshop.com.br"),
    "pichau": ("pichau", "pichau.com.br"),
    "mercadolivre": ("mercado-livre", "mercadolivre.com.br"),
}


def _resultados(resp, caminho):
    resp.raise_for_status()
    script = BeautifulSoup(resp.text, "html.parser").find(id="__NEXT_DATA__")
    try:
        data = json.loads(script.get_text() if script else "")
        hits = data["props"]
        for chave in caminho:
            hits = hits[chave]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("estrutura de busca não reconhecida") from exc
    if not isinstance(hits, list):
        raise ValueError("lista de resultados inválida")
    return hits


def magalu(termo: str, headers: dict) -> list[tuple[float, str, str]]:
    resp = requests.get("https://www.zoom.com.br/search", params={"q": termo, "page": 1},
                        headers=headers, timeout=30)
    hits = _resultados(resp, ("initialReduxState", "hits", "hits"))
    candidatos = {}
    for item in hits:
        if not isinstance(item, dict) or item.get("type") != "offer":
            continue
        if item.get("merchantName") != "Magazine Luiza" or item.get("marketplace") is not False:
            continue
        codigo = str(item.get("sourceId", ""))
        nome, preco = item.get("name"), item.get("price")
        if not re.fullmatch(r"[0-9]+", codigo) or not isinstance(nome, str) or not nome.strip():
            continue
        if type(preco) not in (int, float) or not math.isfinite(preco) or preco <= 0:
            continue
        candidatos[codigo] = (preco, " ".join(nome.split()), f"https://www.zoom.com.br/lead?oid={codigo}")
    return sorted(candidatos.values())


def _normalizar(texto):
    base = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in base if c.isalnum())


def promobit(loja: str, termo: str, headers: dict) -> list[tuple[float, str, str]]:
    slug, dominio = PROMOBIT[loja]
    busca = _normalizar(termo)
    if not busca:
        raise ValueError("informe letras ou números na busca")
    resp = requests.get(f"https://www.promobit.com.br/promocoes/loja/{slug}/",
                        headers=headers, timeout=30)
    hits = _resultados(resp, ("pageProps", "serverOffers", "offers"))
    agora = datetime.now(timezone.utc)
    candidatos = {}
    for item in hits:
        if not isinstance(item, dict) or item.get("storeDomain") != dominio:
            continue
        if item.get("offerStatusName") not in {"APPROVED", "RECENTS", "TOP_OFFER"}:
            continue
        valor = item.get("offerPrice")
        if item.get("offerPriceType") != "NORMAL" or type(valor) not in (int, float):
            continue
        if not math.isfinite(valor) or valor <= 0:
            continue
        try:
            data = datetime.fromisoformat(item.get("offerPublished"))
        except (ValueError, TypeError):
            continue
        if not data.tzinfo or not agora - timedelta(hours=96) <= data <= agora:
            continue
        codigo = str(item.get("offerId", ""))
        caminho = item.get("offerSlug")
        titulo = item.get("offerTitle")
        if not isinstance(titulo, str) or busca not in _normalizar(titulo):
            continue
        if not re.fullmatch(r"[0-9]+", codigo) or not isinstance(caminho, str) or not re.fullmatch(r"[a-z0-9-]+", caminho):
            continue
        cupom = item.get("offerCoupon")
        detalhe = f" | cupom anunciado: {cupom}" if cupom else ""
        nome = f"{titulo} | publicação: {data.isoformat(timespec='minutes')}{detalhe}"
        candidatos[codigo] = (valor, " ".join(nome.split()), f"https://www.promobit.com.br/oferta/{caminho}/")
    return sorted(candidatos.values())
