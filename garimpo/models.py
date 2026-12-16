from __future__ import annotations

import re
from .hardware import cpu_matches, cpu_slug, ram_matches, validar_ram
from urllib.parse import urlsplit
from dataclasses import dataclass, field


@dataclass
class Offer:
    store: str
    code: str
    name: str
    url: str
    seller: str
    official: bool          # vendido pela própria loja (não marketplace)
    price_avista: float     # PIX / boleto
    price_parcelado: float  # cartão, parcelado sem juros
    available: bool
    promo: str | None = None
    openbox: bool = False   # produto aberto / vitrine
    so_pix: bool = False    # a loja só informa o preço no PIX (price_parcelado = price_avista)

    envio_estimado: str | None = None
    importacao: bool = False

    @property
    def preco_ref(self) -> float:
        """Preço usado para ordenar e comparar alertas do mesmo item."""
        return self.price_avista if self.so_pix else self.price_parcelado


@dataclass
class Limits:
    alvo_parcelado: float | None = None
    teto_parcelado: float | None = None
    alvo_avista: float | None = None
    teto_avista: float | None = None
    origem: str = "manual"   # "manual" ou "auto (N dias)"


_GPU = re.compile(r"(?<![a-z0-9])(?:rtx|gtx|rx)[ -]*\d{3,4}(?!\d)"
                  r"(?:[ -]*(?:ti(?:[ -]*super)?|super|xtx|xt|gre))?\b", re.I)
_MEMORIA = re.compile(r"(?<!\d)(\d{1,3})\s*g(?:b)?\b", re.I)
_SISTEMA = re.compile(r"\b(?:notebook|laptop|computador|pc gamer|kit|desktop|bundle|waterblock)\b", re.I)


def _chip(text: str) -> str:
    return re.sub(r"[ -]", "", text.lower())


def gpu_identidade(title: str) -> tuple[str, int] | None:
    """Assinatura conservadora: só identifica uma GPU com capacidade explícita."""
    chips = {_chip(x) for x in _GPU.findall(title)}
    sizes = {int(x) for x in _MEMORIA.findall(title)}
    if len(chips) != 1 or len(sizes) != 1:
        return None
    chip, size = chips.pop(), sizes.pop()
    return (chip, size) if gpu_matches(title, chip, size) else None


def gpu_matches(title: str, gpu: str, vram: int | None) -> bool:
    if _SISTEMA.search(title) or {_chip(x) for x in _GPU.findall(title)} != {_chip(gpu)}:
        return False
    if vram is None:
        return True
    # Não confundir RAM de sistema com memória da placa nem escolher entre variantes.
    sizes = {int(x) for x in _MEMORIA.findall(title)}
    if sizes != {vram} or re.search(r"\b(?:ram|ddr[345])\b", title, re.I):
        return False
    return True


@dataclass
class Product:
    key: str
    nome: str
    incluir: list[str]                    # regex que o nome PRECISA ter (todas)
    buscas: dict[str, list[str]] = field(default_factory=dict)   # loja -> termos de busca
    codigos: dict[str, list] = field(default_factory=dict)       # loja -> códigos de produto
    excluir: list[str] = field(default_factory=list)  # regex proibidas (qualquer)
    vendedores: str = "todos"             # "todos" ou "oficial" (só a própria loja)
    vendedores_bloqueados: list[str] = field(default_factory=list)
    aceitar_openbox: bool = False         # open box costuma ser mais barato, mas é produto aberto
    so_loja_oficial: bool | None = None   # compatibilidade com configs antigos
    auto: bool = True                     # calcula alvo/teto pelo histórico quando houver dados
    teto_parcelado: float | None = None
    alvo_parcelado: float | None = None
    teto_avista: float | None = None
    alvo_avista: float | None = None

    gpu: str | None = None
    vram_gb: int | None = None
    urls: list[str] = field(default_factory=list)

    cpu: str | None = None
    ram: dict | None = None

    def __post_init__(self):
        if sum(x is not None for x in (self.gpu, self.cpu, self.ram)) > 1:
            raise ValueError("Escolha apenas um tipo: gpu, cpu ou ram")
        if self.ram is not None:
            validar_ram(self.ram)
        if self.cpu is not None:
            cpu_slug(self.cpu)
        # Converter apenas URLs reconhecidas em IDs. O adaptador reconstrói o destino.
        if not isinstance(self.urls, list):
            raise ValueError(f"{self.key}: urls deve ser uma lista")
        self.codigos = {k: list(v) for k, v in self.codigos.items()}
        for raw in self.urls:
            url = urlsplit(raw if isinstance(raw, str) else "")
            match = None
            loja = None
            if url.scheme == "https":
                if url.netloc.lower() in ("kabum.com.br", "www.kabum.com.br"):
                    match = re.fullmatch(r"/produto/([0-9]+)(?:/[^/]*)?/?", url.path)
                    loja = "kabum"
                elif url.netloc.lower() in ("amazon.com.br", "www.amazon.com.br"):
                    match = re.fullmatch(r"/(?:[a-zA-Z0-9_-]+/)?dp/([A-Z0-9]{10})/?", url.path)
                    loja = "amazon"
                elif url.netloc.lower() == "www.waz.com.br":
                    match = re.fullmatch(r"/([a-zA-Z0-9_-]+)/p/?", url.path)
                    loja = "waz"
                elif url.netloc.lower() == "powertecgaming.com.br":
                    match = re.fullmatch(r"/([a-zA-Z0-9_-]+(?:\.html)?)/?", url.path)
                    loja = "powertec"
            if not loja or not match:
                raise ValueError(f"{self.key}: URL inválida; use página HTTPS de produto KaBuM, Powertec, Amazon ou WAZ")
            codes = self.codigos.setdefault(loja, [])
            if match[1] not in map(str, codes):
                codes.append(match[1])
        if self.gpu is not None and (not isinstance(self.gpu, str) or not _GPU.fullmatch(self.gpu)):
            raise ValueError(f"{self.key}: modelo de gpu inválido (ex.: RTX 5060 Ti)")
        if self.vram_gb is not None and (not self.gpu or type(self.vram_gb) is not int or self.vram_gb <= 0):
            raise ValueError(f"{self.key}: vram_gb exige gpu e capacidade inteira positiva")
        if self.so_loja_oficial is not None:
            self.vendedores = "oficial" if self.so_loja_oficial else "todos"
        if self.vendedores not in ("todos", "oficial"):
            raise ValueError(f"{self.key}: vendedores deve ser 'todos' ou 'oficial'")

    @property
    def manual_limits(self) -> Limits:
        return Limits(self.alvo_parcelado, self.teto_parcelado, self.alvo_avista, self.teto_avista)

    def matches(self, offer: Offer) -> bool:
        if not offer.available:
            return False
        if self.vendedores == "oficial" and not offer.official:
            return False
        if offer.openbox and not self.aceitar_openbox:
            return False
        seller = offer.seller.lower()
        if any(b.lower() in seller for b in self.vendedores_bloqueados):
            return False
        return self.matches_title(offer.name)

    def matches_title(self, name: str) -> bool:
        """Somente filtros de título; não confirma estoque, vendedor ou preço."""
        if self.ram and not ram_matches(name, self.ram):
            return False
        if self.cpu and not cpu_matches(name, self.cpu):
            return False
        if self.gpu and not gpu_matches(name, self.gpu, self.vram_gb):
            return False
        if not all(re.search(p, name, re.IGNORECASE) for p in self.incluir):
            return False
        if any(re.search(p, name, re.IGNORECASE) for p in self.excluir):
            return False
        return True


def faixas(offer: Offer, lim: Limits) -> dict[str, float]:
    valores = {"avista": offer.price_avista}
    if not offer.so_pix:
        valores["parcelado"] = offer.price_parcelado
    atingidas = {}
    for modo, preco in valores.items():
        for faixa in ("alvo", "teto"):
            limite = getattr(lim, f"{faixa}_{modo}")
            if limite is not None and preco <= limite:
                atingidas[f"{faixa}:{modo}"] = preco
                break
    return atingidas


def level(offer: Offer, lim: Limits) -> str | None:
    niveis = {k.split(":")[0] for k in faixas(offer, lim)}
    return "alvo" if "alvo" in niveis else "teto" if niveis else None
