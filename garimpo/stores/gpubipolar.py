"""Fonte: planilha pública do GPU Bipolar (https://gpubipolar.com/planilha).

O GPU Bipolar publica uma planilha do Google com as ofertas de placas de vídeo
de ~19 lojas (KaBuM, Pichau, Terabyte, Magalu...), atualizada a cada poucos
minutos. Lemos as abas pelo export CSV público do Google Sheets.

No config, o "termo" é o NOME DA ABA:  "GPU NVIDIA" ou "GPU AMD".
Linhas de dados:  "NN", "", Nome, "R$ à vista", "R$ parcelado", Loja

Considere apoiar o projeto deles: https://apoia.se/gpubipolar
"""
from __future__ import annotations

import csv
import hashlib
import io
from urllib.parse import quote

from ..models import Offer

SHEET_ID = "161ltXHy02Mz8ZFt3ad6EEzdRbNYoYd7vtNSv-x6qLUU"
LINK = "https://gpubipolar.com/planilha"


def sheet_url(aba: str, sheet_id: str = SHEET_ID) -> str:
    return (
        f"https://docs.google.com/spreadsheets/d/{sheet_id}/gviz/tq"
        f"?tqx=out:csv&sheet={quote(aba)}"
    )


def brl_to_float(s: str) -> float | None:
    s = (s or "").replace("R$", "").replace("\xa0", "").strip()
    if not s:
        return None
    try:
        v = float(s.replace(".", "").replace(",", "."))
    except ValueError:
        return None
    return v if v > 0 else None


def parse_csv(text: str) -> list[Offer]:
    offers: dict[str, Offer] = {}
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 6 or not row[0].strip().isdigit():
            continue  # cabeçalhos e títulos de seção
        nome, avista, parcelado, site = row[2].strip(), brl_to_float(row[3]), brl_to_float(row[4]), row[5].strip()
        if not nome or not site or not (avista or parcelado):
            continue
        code = hashlib.sha1(f"{site}|{nome}".encode()).hexdigest()[:12]
        offers[code] = Offer(
            store=site.lower(),
            code=code,
            name=nome,
            url=LINK,
            seller=f"{site} (via GPU Bipolar)",
            official=True,
            price_avista=avista or parcelado,
            price_parcelado=parcelado or avista,
            available=True,  # a planilha só lista o que está à venda
        )
    return list(offers.values())


def fetch(session, aba: str, max_pages: int = 1) -> list[Offer]:
    resp = session.get(sheet_url(aba), timeout=30)
    resp.raise_for_status()
    if "text/html" in resp.headers.get("Content-Type", ""):
        raise ValueError("GPU Bipolar: a planilha não respondeu em CSV (pode ter deixado de ser pública)")
    return parse_csv(resp.text)
