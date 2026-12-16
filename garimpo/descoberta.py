"""Descoberta manual em agregadores. Não produz Offer nem alimenta o monitor."""
import argparse
import hashlib
import json
import math
import re
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import parse_qsl, urlencode, urlsplit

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


def corresponde(termo, titulo):
    """Aceita palavras unidas (RTX5060Ti), mas não prefixos (mousepad)."""
    alvo = _normalizar(termo)
    palavras = re.findall(r"[^\W_]+", titulo.casefold())
    for i in range(len(palavras)):
        trecho = ""
        for palavra in palavras[i:]:
            trecho += _normalizar(palavra)
            if trecho == alvo:
                return True
            if not alvo.startswith(trecho):
                break
    return False


def promobit(loja: str, termo: str, headers: dict, *, encerradas=None, paginas=None) -> list[Candidato]:
    busca = _normalizar(termo)
    if not busca:
        raise ValueError("informe letras ou números na busca")
    if paginas is None:
        paginas = {}
    if loja not in paginas:
        try:
            paginas[loja] = _pagina_promobit(loja, headers)
        except (ValueError, requests.RequestException) as exc:
            paginas[loja] = exc
    pagina = paginas[loja]
    if isinstance(pagina, Exception):
        raise pagina.with_traceback(None)
    return _filtrar_promobit(loja, pagina, busca, encerradas)


def _pagina_promobit(loja, headers):
    slug, dominio = PROMOBIT[loja]
    resp = requests.get(f"https://www.promobit.com.br/promocoes/loja/{slug}/",
                        headers=headers, timeout=30)
    hits = _resultados(resp, ("pageProps", "serverOffers", "offers"))
    if hits and not any(isinstance(h, dict) and h.get("storeDomain") == dominio for h in hits):
        raise ValueError("domínio da loja não encontrado na página")
    return hits


def _filtrar_promobit(loja, hits, busca, encerradas):
    dominio = PROMOBIT[loja][1]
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
        if not isinstance(titulo, str) or not titulo.strip() or (busca and not corresponde(busca, titulo)):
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
    r"\b(?:90YV[A-Z0-9]{4}-[A-Z0-9]{6}|ZT-[A-Z0-9]{6,12}-[A-Z0-9]{3,5}(?:-NAC)?|"
    r"912-V\d{3}-\d{3}|GV-[A-Z0-9]{5,20}-\d{1,2}GD)\b(?![-/][A-Z0-9])", re.I
)


def assinatura(item):
    identidade = gpu_identidade(item.titulo)
    codigos = set(_PART_NUMBER.findall(item.titulo.upper()))
    if identidade and len(codigos) == 1 and not _USADO.search(item.titulo):
        return item.loja, identidade, codigos.pop()
    return None


def agrupar(itens: list[Candidato]) -> list[list[Candidato]]:
    """Une a apresentação do produto, nunca apaga ofertas de vendedores desconhecidos."""
    grupos = {}
    vistas = set()
    for item in sorted(itens, key=lambda c: c.preco):
        origem = (item.loja, item.fonte, item.codigo)
        if origem in vistas:
            continue
        vistas.add(origem)
        chave = assinatura(item) or origem
        grupos.setdefault(chave, []).append(item)
    return list(grupos.values())


# Domínios de destino explícitos; encurtadores passam por validação separada.
DESTINOS = {
    "pichau": ("pichau", "www.pichau.com.br"),
    "terabyte": ("terabyte", "www.terabyteshop.com.br"),
    "gigantec": ("gigantec", "www.gigantec.com.br"),
    "magazine-luiza": ("magalu", "www.magazinevoce.com.br"),
    "mercado-livre": ("mercadolivre", "produto.mercadolivre.com.br"),
}


def limpar_ml(url):
    """Remove rastreamento sem perder o anúncio selecionado nem o vendedor."""
    partes = urlsplit(url)
    parametros = dict(parse_qsl(partes.query))
    fragmento = dict(parse_qsl(partes.fragment))
    manter = {k: v for k, v in parametros.items() if k in {
        "pdp_filters", "seller_id", "item_id", "variation", "variation_id", "attributes"}}
    wid = parametros.get("wid") or fragmento.get("wid", "")
    if re.fullmatch(r"MLB[0-9]+", wid) and "item_id" not in manter:
        manter.setdefault("pdp_filters", "item_id:" + wid)
    if fragmento.get("seller_id", "").isdigit():
        manter.setdefault("seller_id", fragmento["seller_id"])
    return partes._replace(query=urlencode(manter), fragment="").geturl()


def codigo_hb(url, *, legado=False):
    link = urlsplit(url)
    chave = link.netloc.lower() + link.path.rstrip("/")
    if not legado and produto_ml(url):
        dados = dict(parse_qsl(urlsplit(limpar_ml(url)).query))
        filtro = dados.get("pdp_filters", "")
        if re.fullmatch(r"item_id:MLB[0-9]+", filtro):
            dados.setdefault("item_id", dados.pop("pdp_filters").split(":")[1])
        if dados:
            chave += "?" + urlencode(sorted(dados.items()))
    return hashlib.sha256(chave.encode()).hexdigest()[:24]


def produto_ml(url):
    link = urlsplit(url)
    if link.scheme != "https":
        return False
    return bool((link.netloc == "www.mercadolivre.com.br" and
                 re.fullmatch(r"/(?:[\w-]+/)?(?:up|p)/MLBU?[0-9]+/?", link.path)) or
                (link.netloc == "produto.mercadolivre.com.br" and
                 re.fullmatch(r"/MLB-[0-9]+-[\w-]+/?", link.path)))


def meli(url, titulo, headers):
    """Só a vitrine conhecida e seu CTA principal. Não navegar no produto."""
    identidade = gpu_identidade(titulo)
    if not identidade or not re.fullmatch(r"https://meli\.la/[A-Za-z0-9]+", url):
        return None
    resp = requests.get(url, headers=headers, timeout=8, allow_redirects=False)
    destino = resp.headers.get("Location", "")
    if resp.status_code not in (301, 302, 303, 307, 308) or not destino.startswith(
            "https://www.mercadolivre.com.br/social/hardwarebarato?"):
        return None
    pagina = requests.get(destino, headers=headers, timeout=8, allow_redirects=False)
    if pagina.status_code != 200:
        return None
    soup = BeautifulSoup(pagina.text, "html.parser")
    meta = soup.select_one('meta[property="og:title"]')
    nome = str(meta.get("content", "")) if meta else ""
    if gpu_identidade(nome) != identidade or _USADO.search(nome):
        return None
    links = {str(a["href"]) for a in soup.select("a[href]") if a.get_text(strip=True) == "Ir para produto"}
    if len(links) == 1:
        alvo = links.pop()
        if produto_ml(alvo):
            return alvo
    return None


def hardwarebarato(slug, headers):
    if "/" not in slug:
        slug = "placas-de-video/" + slug
    partes = slug.split("/")
    if (partes[0] not in {"placas-de-video", "processadores", "placas-mae", "fontes", "memorias-ram"}
            or len(partes) != (3 if partes[0] == "placas-mae" else 2)
            or not all(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", x) for x in partes)):
        raise ValueError("Hardware Barato: categoria ou identificador inválido")
    url = f"https://www.hardwarebarato.com/produtos/{slug}"
    resp = requests.get(url, headers=headers, timeout=30, allow_redirects=False)
    resp.raise_for_status()
    if resp.is_redirect is True:
        raise ValueError("Hardware Barato: página redirecionada")
    soup = BeautifulSoup(resp.text, "html.parser")
    rows = soup.select('table[data-slot="table"] tbody tr')
    # A tabela histórica continua presente mesmo sem ofertas atuais.
    if not rows and any(h.get_text(" ", strip=True) == "Sem ofertas ativas no momento"
                        for h in soup.select("h2")):
        return []
    candidatos = {}
    reconhecidas = 0
    curtos = 0
    for row in rows:
        cols = row.select("td")
        tag = row.select_one("a[href] [data-valor-real]")
        if len(cols) < 4 or not tag:
            continue
        valor = str(tag["data-valor-real"]).strip()
        if not re.fullmatch(r"R\$\s*[0-9]{1,3}(?:\.[0-9]{3})*,[0-9]{2}", valor):
            continue
        reconhecidas += 1
        origem = cols[1].get_text(strip=True).lower()
        if partes[0] == "memorias-ram":
            logo = cols[-1].select_one("img[alt]")
            origem = str(logo["alt"]).strip().lower().replace(" ", "-") if logo else ""
        destino = DESTINOS.get(origem)
        if not destino:
            continue
        loja, host = destino
        anchor = tag.find_parent("a")
        if not anchor:
            continue
        href = str(anchor["href"])
        nome = " ".join(cols[0].stripped_strings)
        if loja == "mercadolivre":
            if href.startswith("https://meli.la/") and curtos < 2 and gpu_identidade(nome):
                curtos += 1
                try:
                    href = meli(href, nome, headers) or ""
                except (requests.RequestException, ValueError):
                    continue
            if not produto_ml(href):
                continue
            href = limpar_ml(href)
            host = urlsplit(href).netloc
        link = urlsplit(href)
        if link.scheme != "https" or link.netloc.lower() != host or len(link.path) < 2:
            continue
        preco = float(valor[2:].strip().replace(".", "").replace(",", "."))
        if not nome or not math.isfinite(preco) or preco <= 0 or _USADO.search(nome):
            continue
        codigo = codigo_hb(href)
        candidatos[codigo] = Candidato(loja, "Hardware Barato", codigo, nome, preco, href)
    if not reconhecidas:
        raise ValueError("Hardware Barato: tabela de preços não reconhecida")
    return list(candidatos.values())


def modelo_hb(gpu, memoria):
    match = re.fullmatch(r"(rtx|gtx|rx)([0-9]{3,4})(ti|tisuper|super|xt|xtx|gre)?", _normalizar(gpu or ""))
    if not match:
        raise ValueError("hardwarebarato automático requer gpu")
    serie, numero, variante = match.groups()
    slug = f"{serie}-{numero}" + ("-" + variante.replace("tisuper", "ti-super") if variante else "")
    if slug in {"rtx-3060", "rtx-4060-ti", "rtx-5060-ti", "rx-9060-xt"}:
        if not memoria:
            raise ValueError(f"{slug}: informe vram_gb")
        slug += f"-{memoria}gb"
    return slug


def boletando(termo, headers, encerradas):
    """Uma página de publicações, nunca o destino comercial do anúncio."""
    if not _normalizar(termo):
        raise ValueError("informe letras ou números na busca")
    resp = requests.get("https://boletando.com/", params={"s": termo}, headers=headers,
                        timeout=30, allow_redirects=False)
    resp.raise_for_status()
    if resp.status_code != 200:
        raise ValueError("Boletando: resposta inesperada")
    soup = BeautifulSoup(resp.text, "html.parser")
    cards = soup.select("article.oferta-card")
    if (not cards and soup.find("h1", string=re.compile(r"Resultados da busca", re.I))
            and soup.find(string=re.compile(r"^\s*Nenhuma oferta encontrada\.?\s*$", re.I))):
        return []
    agora = datetime.now(timezone.utc)
    candidatos, fim = {}, set()
    aliases = {"magazineluiza": "magalu", "terabyteshop": "terabyte"}
    reconhecidos = 0
    for card in cards:
        link = card.select_one(".oferta-card-title a[href]")
        badge = card.select_one(".oferta-card-store-badge[title]")
        tempo = card.select_one("time[datetime]")
        if not link or not badge:
            continue
        url = str(link["href"])
        identidade = re.fullmatch(r"https://boletando\.com/[a-z0-9-]+/\?oferta=([0-9]+)", url)
        loja = _normalizar(str(badge["title"]))
        loja = aliases.get(loja, loja)
        nome = " ".join(link.stripped_strings)
        if not identidade or not loja or not nome:
            continue
        codigo = identidade[1]
        if "expired" in card.get("class", []):
            fim.add(("Boletando", loja, codigo))
            reconhecidos += 1
            continue
        preco = card.select_one(".oferta-card-price")
        if not preco or not tempo:
            continue
        valor = re.fullmatch(r"R\$\s*((?:\d{1,3}(?:\.\d{3})+|\d+),\d{2})", preco.get_text(strip=True))
        if not valor:
            continue
        total = float(valor[1].replace(".", "").replace(",", "."))
        try:
            data = datetime.fromisoformat(str(tempo["datetime"]))
        except ValueError:
            continue
        if not data.tzinfo or not math.isfinite(total) or total <= 0:
            continue
        reconhecidos += 1
        if not agora - timedelta(hours=JANELA_HORAS) <= data <= agora or not corresponde(termo, nome):
            continue
        botao = card.select_one("[data-coupon]")
        cupom = str(botao["data-coupon"]).strip() if botao else ""
        candidatos[loja, codigo] = Candidato(loja, "Boletando", codigo, nome, total, url, data, cupom)
    if not reconhecidos:
        raise ValueError("Boletando: vitrine não reconhecida")
    encerradas.update(fim)
    return [v for k, v in candidatos.items() if ("Boletando", *k) not in fim]


def fontes(destino):
    if destino in ("promotech", "setupbarato"):
        return [("Promotech" if destino == "promotech" else "SetupBarato", destino)]
    if destino == "boletando":
        return [("Boletando", destino)]
    if destino == "hardwarebarato":
        return [("Hardware Barato", destino)]
    consultas = []
    if destino in ("magalu", "todas"):
        consultas.append(("Zoom", "magalu"))
    for loja in PROMOBIT:
        if destino == "todas" or (loja != "magalu" and destino == loja):
            consultas.append(("Promobit", loja))

    return consultas


def consultar(fonte, loja, termo, headers, filtro, *, paginas=None):
    encerradas = set()
    if fonte == "Hardware Barato":
        lote = hardwarebarato(termo, headers)
    elif fonte == "Promotech":
        from .comparadores import promotech
        lote = promotech(termo, headers, filtro)
    elif fonte == "SetupBarato":
        from .comparadores import setupbarato
        lote = setupbarato(termo, headers)
    elif fonte == "Boletando":
        lote = boletando(termo, headers, encerradas)
    elif fonte == "Zoom":
        lote = magalu(termo, headers)
    else:
        lote = promobit(loja, termo, headers, encerradas=encerradas, paginas=paginas)
    if filtro.gpu:
        lote = [c for c in lote if gpu_matches(c.titulo, filtro.gpu, filtro.vram_gb)
                and not _USADO.search(c.titulo)]
    return lote, encerradas


def executar(args: list[str], headers: dict, radar_path: str | None = None) -> None:
    parser = argparse.ArgumentParser(prog="python -m garimpo radar" if radar_path else "python -m garimpo descobrir")
    parser.add_argument("loja", choices=["todas", "hardwarebarato", "boletando", "promotech", "setupbarato", *PROMOBIT])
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
    if opt.loja == "hardwarebarato":
        print("Hardware Barato: preços indiretos, sem data confirmada; apenas destinos de produto aceitos.")
    elif opt.loja in ("promotech", "setupbarato"):
        print("Comparador: preço anunciado, não é confirmação de parcelamento ou estoque.")
    elif opt.loja == "boletando":
        print(f"Boletando: publicações de até {JANELA_HORAS} h.")
    elif opt.loja != "magalu":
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

def cobertura(args, headers):
    """Amostra pública sem estado: uma página do Promobit por loja, não por termo."""
    parser = argparse.ArgumentParser(prog="python -m garimpo cobertura")
    parser.add_argument("termos", nargs="+", help="termos separados; use aspas para frases")
    parser.add_argument("--placa", action="append", default=[], help="slug no Hardware Barato")
    opt = parser.parse_args(args)
    if not all(_normalizar(t) for t in opt.termos):
        parser.error("termo vazio")
    print("Amostra da primeira página. Zero resultados não confirma falta de estoque.")
    sucessos = 0
    for loja, (_, dominio) in PROMOBIT.items():
        try:
            hits = _pagina_promobit(loja, headers)
            registros = [h for h in hits if isinstance(h, dict) and h.get("storeDomain") == dominio]
            fim = sum(h.get("offerStatusName") == "FINISHED" for h in registros)
            lote = _filtrar_promobit(loja, registros, "", None)
            contagens = [f"{t}={sum(corresponde(t, c.titulo) for c in lote)}"
                         for t in opt.termos]
            print(f"Promobit/{loja}: lidas={len(registros)} encerradas={fim} "
                  f"elegíveis({JANELA_HORAS}h)={len(lote)} | " + " | ".join(contagens))
            sucessos += 1
        except (ValueError, requests.RequestException) as exc:
            print(f"Promobit/{loja}: erro: {exc}")
    for termo in dict.fromkeys(opt.termos):
        try:
            lote = magalu(termo, headers)
            print(f"Zoom/magalu: {termo}={len(lote)} (retorno da busca, sem filtro de modelo)")
            sucessos += 1
        except (ValueError, requests.RequestException) as exc:
            print(f"Zoom/magalu: {termo}: erro: {exc}")
    for slug in dict.fromkeys(opt.placa):
        try:
            lote = hardwarebarato(slug, headers)
            for loja, _ in DESTINOS.values():
                print(f"Hardware Barato/{loja}: {slug}={sum(c.loja == loja for c in lote)} links aceitos")
            sucessos += 1
        except (ValueError, requests.RequestException) as exc:
            print(f"Hardware Barato/{slug}: erro: {exc}")
    if not sucessos:
        raise SystemExit("Nenhuma consulta concluída")