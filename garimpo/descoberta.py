"""Consulta manual ao Zoom. Não produz Offer nem alimenta o monitor."""
import json
import math
import re

import requests
from bs4 import BeautifulSoup


def magalu(termo: str, headers: dict) -> list[tuple[float, str, str]]:
    resp = requests.get("https://www.zoom.com.br/search", params={"q": termo, "page": 1},
                        headers=headers, timeout=30)
    resp.raise_for_status()
    script = BeautifulSoup(resp.text, "html.parser").find(id="__NEXT_DATA__")
    try:
        data = json.loads(script.get_text() if script else "")
        hits = data["props"]["initialReduxState"]["hits"]["hits"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("estrutura de busca não reconhecida") from exc
    if not isinstance(hits, list):
        raise ValueError("lista de resultados inválida")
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
