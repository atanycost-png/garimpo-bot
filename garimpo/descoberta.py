"""Descoberta manual em agregadores. Não produz Offer nem alimenta o monitor."""
import argparse
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import requests
from bs4 import BeautifulSoup

from .models import Product, gpu_identidade, gpu_matches
from .telegram import brl


@dataclass(frozen=True)
class Candidato:
    loja: str
    fonte: str
    codigo: str
    titulo: str
    preco: float
    link: str
    publicado: datetime | None = None
    cupom: str = ""

    def linha(self):
        data = f" | publicação: {self.publicado.isoformat(timespec='minutes')}" if self.publicado else ""
        cupom = f" | cupom anunciado: {self.cupom}" if self.cupom else ""
        return f"{brl(self.preco)} | {self.loja} via {self.fonte} | {self.titulo}{data}{cupom} | {self.link}"


JANELA_HORAS = 96
PROMOBIT = {
    "magalu": ("magazine-luiza", "magazineluiza.com.br"),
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


def magalu(termo: str, headers: dict) -> list[Candidato]:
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
        candidatos[codigo] = Candidato("magalu", "Zoom", codigo, " ".join(nome.split()), preco,
                                       f"https://www.zoom.com.br/lead?oid={codigo}")
    return list(candidatos.values())


def _normalizar(texto):
    base = unicodedata.normalize("NFD", texto.casefold())
    return "".join(c for c in base if c.isalnum())


def promobit(loja: str, termo: str, headers: dict, *, encerradas=None) -> list[Candidato]:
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
        if encerradas is not None and item.get("offerStatusName") == "FINISHED":
            codigo = str(item.get("offerId", ""))
            if re.fullmatch(r"[0-9]+", codigo):
                encerradas.add(("Promobit", loja, codigo))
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
        if not data.tzinfo or not agora - timedelta(hours=JANELA_HORAS) <= data <= agora:
            continue
        codigo = str(item.get("offerId", ""))
        caminho = item.get("offerSlug")
        titulo = item.get("offerTitle")
        if not isinstance(titulo, str) or busca not in _normalizar(titulo):
            continue
        if not re.fullmatch(r"[0-9]+", codigo) or not isinstance(caminho, str) or not re.fullmatch(r"[a-z0-9-]+", caminho):
            continue
        cupom = " ".join(str(item.get("offerCoupon") or "").split())
        candidatos[codigo] = Candidato(loja, "Promobit", codigo, " ".join(titulo.split()), valor,
                                       f"https://www.promobit.com.br/oferta/{caminho}/", data, cupom)
    return list(candidatos.values())


_USADO = re.compile(r"\b(open[ -]?box|recondicionad[oa]|usad[oa]|vitrine)\b", re.I)
# Famílias de códigos de fabricante observadas nos títulos, não IDs de publicação.
_PART_NUMBER = re.compile(
    r"\b(?:90YV[A-Z0-9]{4}-[A-Z0-9]{6}|ZT-[A-Z0-9]{6,12}-[A-Z0-9]{3,5}|"
    r"912-V\d{3}-\d{3}|GV-[A-Z0-9]{5,20}-\d{1,2}GD)\b(?![-/][A-Z0-9])", re.I
)


def agrupar(itens: list[Candidato]) -> list[list[Candidato]]:
    """Une a apresentação do produto, nunca apaga ofertas de vendedores desconhecidos."""
    grupos = {}
    vistas = set()
    for item in sorted(itens, key=lambda c: c.preco):
        origem = (item.loja, item.fonte, item.codigo)
        if origem in vistas:
            continue
        vistas.add(origem)
        chave = origem
        identidade = gpu_identidade(item.titulo)
        codigos = set(_PART_NUMBER.findall(item.titulo.upper()))
        if identidade and len(codigos) == 1 and not _USADO.search(item.titulo):
            chave = (item.loja, identidade, codigos.pop())
        grupos.setdefault(chave, []).append(item)
    return list(grupos.values())


def fontes(destino):
    consultas = []
    if destino in ("magalu", "todas"):
        consultas.append(("Zoom", "magalu"))
    for loja in PROMOBIT:
        if destino == "todas" or (loja != "magalu" and destino == loja):
            consultas.append(("Promobit", loja))

    return consultas


def consultar(fonte, loja, termo, headers, filtro):
    encerradas = set()
    if fonte == "Zoom":
        lote = magalu(termo, headers)
    else:
        lote = promobit(loja, termo, headers, encerradas=encerradas)
    if filtro.gpu:
        lote = [c for c in lote if gpu_matches(c.titulo, filtro.gpu, filtro.vram_gb)
                and not _USADO.search(c.titulo)]
    return lote, encerradas


def executar(args: list[str], headers: dict, radar_path: str | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m garimpo radar" if radar_path else "python -m garimpo descobrir")
    parser.add_argument("loja", choices=["todas", *PROMOBIT])
    parser.add_argument("termo")
    parser.add_argument("--gpu", help="modelo da placa, por exemplo RTX 5060 Ti")
    parser.add_argument("--vram", type=int, help="capacidade em GB; requer --gpu")
    opt = parser.parse_args(args)
    termo = opt.termo.strip()
    if not _normalizar(termo):
        parser.error("informe um termo de busca")
    try:
        filtro = Product("descoberta", termo, [], gpu=opt.gpu, vram_gb=opt.vram)
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    consultas = fontes(opt.loja)
    itens = []
    erros = []
    encerradas = set()
    for fonte, loja in consultas:
        try:
            lote, fim_lote = consultar(fonte, loja, termo, headers, filtro)
            encerradas.update(fim_lote)
        except (ValueError, requests.RequestException) as exc:
            erros.append(f"{fonte} / {loja}: {exc}")
            continue
        print(f"{fonte} / {loja}: {len(lote)} após filtros")
        itens.extend(lote)
    if len(erros) == len(consultas):
        raise SystemExit("Consulta não concluída: " + "; ".join(erros))
    if erros:
        print("Resultado parcial: " + "; ".join(erros))
    print("Primeira página. Preço, vendedor e estoque não confirmados na loja.")
    print("Radar local, sem alertas." if radar_path else "Sem histórico ou alertas.")
    if opt.loja in ("magalu", "todas"):
        print("Zoom: data de atualização do preço não confirmada.")
    if opt.loja != "magalu":
        print(f"Promobit: publicações de até {JANELA_HORAS} h. Busca vazia não confirma falta de estoque.")
    grupos = agrupar(itens)
    estados = {}
    if radar_path:
        from .radar import registrar
        estados = registrar(radar_path, [item for grupo in grupos for item in grupo], encerradas)
    for grupo in grupos:
        if len(grupo) > 1:
            print(f"Mesmo modelo e código de peça ({len(grupo)} anúncios):")
        for item in grupo:
            prefixo = f"[{estados[item]}] " if radar_path else ""
            print(("  " if len(grupo) > 1 else "") + prefixo + item.linha())
    print(f"Candidatos: {sum(map(len, grupos))} | Grupos: {len(grupos)}")