from __future__ import annotations

import re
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


@dataclass
class Limits:
    alvo_parcelado: float | None = None
    teto_parcelado: float | None = None
    alvo_avista: float | None = None
    teto_avista: float | None = None
    origem: str = "manual"   # "manual" ou "auto (N dias)"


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

    def __post_init__(self):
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
        name = offer.name
        if not all(re.search(p, name, re.IGNORECASE) for p in self.incluir):
            return False
        if any(re.search(p, name, re.IGNORECASE) for p in self.excluir):
            return False
        return True


def level(offer: Offer, lim: Limits) -> str | None:
    """'alvo' (bom negócio), 'teto' (preço aceitável) ou None."""
    def hit(price, limit):
        return limit is not None and price <= limit

    if hit(offer.price_parcelado, lim.alvo_parcelado) or hit(offer.price_avista, lim.alvo_avista):
        return "alvo"
    if hit(offer.price_parcelado, lim.teto_parcelado) or hit(offer.price_avista, lim.teto_avista):
        return "teto"
    return None
