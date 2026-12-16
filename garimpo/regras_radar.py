"""Converte a configuração de produtos em buscas independentes do banco do monitor."""
import re
from decimal import Decimal

from . import descoberta
from .models import Product
from .hardware import cpu_matches, cpu_slug, ram_matches


FONTES = {
    "promotech": "Promotech", "setupbarato": "SetupBarato", "boletando": "Boletando",
    "zoom": "Zoom", "promobit": "Promobit", "hardwarebarato": "Hardware Barato",
}


def derivar(produto, cfg, alertar_teto):
    if not isinstance(cfg, dict) or type(cfg.get("ativo", False)) is not bool:
        raise ValueError("radar: use ativo: true ou false")
    if not cfg.get("ativo"):
        return None
    if set(cfg) - {"ativo", "herdar_limites", "fontes", "termo", "alvo", "teto", "incluir", "excluir"}:
        raise ValueError("campo desconhecido no radar do produto")
    if produto.vendedores == "oficial" or produto.vendedores_bloqueados:
        raise ValueError("radar não confirma vendedores; use uma busca independente ou desative o radar do produto")
    herdar = cfg.get("herdar_limites", False)
    if type(herdar) is not bool:
        raise ValueError("herdar_limites deve ser booleano")
    regra = {k: v for k, v in cfg.items() if k not in ("ativo", "herdar_limites")}
    if herdar:
        if "alvo" in regra or "teto" in regra:
            raise ValueError("não misture limites próprios e herdados")
        if produto.alvo_avista is not None:
            regra["alvo"] = produto.alvo_avista
        if alertar_teto and produto.teto_avista is not None:
            regra["teto"] = produto.teto_avista
        if not {"alvo", "teto"}.intersection(regra):
            raise ValueError("herdar_limites requer alvo_avista ou teto_avista habilitado")
    for campo in ("incluir", "excluir"):
        extras = regra.get(campo, [])
        if not isinstance(extras, list):
            raise ValueError(f"{campo} deve ser lista")
        regra[campo] = getattr(produto, campo) + extras
    if not produto.aceitar_openbox:
        regra["excluir"].append(descoberta._USADO.pattern)
    regra.update(gpu=produto.gpu, vram_gb=produto.vram_gb, cpu=produto.cpu, ram=produto.ram)
    regra.setdefault("termo", next((t for termos in produto.buscas.values() for t in termos),
                                   produto.gpu or produto.cpu or produto.nome))
    return regra


def centavos(valor):
    if type(valor) not in (float, int):
        raise ValueError("limite deve ser número em reais")
    numero = Decimal(str(valor))
    if not numero.is_finite() or numero <= 0 or numero * 100 != (numero * 100).to_integral_value():
        raise ValueError("limite deve ser positivo, com até dois decimais")
    return int(numero * 100)


def modelo_hb(regra):
    if regra.get("cpu"):
        return "processadores/" + cpu_slug(regra["cpu"])
    if regra.get("ram"):
        ram = regra["ram"]
        if not ram.get("frequencia"):
            raise ValueError("Hardware Barato automático para RAM exige frequencia")
        return f"memorias-ram/{ram['tipo'].lower()}-{ram['capacidade_gb']}gb-{ram['frequencia']}"
    return descoberta.modelo_hb(regra.get("gpu"), regra.get("vram_gb"))


def validar(regra):
    Product("radar", regra["termo"], [], gpu=regra.get("gpu"), vram_gb=regra.get("vram_gb"),
            cpu=regra.get("cpu"), ram=regra.get("ram"))
    for campo in ("incluir", "excluir"):
        filtros = regra.get(campo, [])
        if not isinstance(filtros, list) or not all(isinstance(f, str) and f.strip() for f in filtros):
            raise ValueError(f"{campo} deve ser lista de expressões")
        for filtro in filtros:
            re.compile(filtro, re.I)
    for campo in ("alvo", "teto"):
        if campo in regra:
            centavos(regra[campo])
    if regra.get("alvo", 0) > regra.get("teto", float("inf")):
        raise ValueError("alvo maior que teto")
    if "fontes" in regra:
        fontes = regra["fontes"]
        if (not isinstance(fontes, list) or not fontes or any(f not in FONTES for f in fontes)
                or regra.get("loja", "todas") != "todas" or "hardwarebarato" in regra):
            raise ValueError("use fontes com loja: todas, sem a opção hardwarebarato")
        if "hardwarebarato" in fontes:
            modelo_hb(regra)


def consultas(buscas):
    grupos = {}
    for regra in buscas:
        termo = regra["termo"].strip()
        filtro = Product("radar", termo, [], gpu=regra.get("gpu"), vram_gb=regra.get("vram_gb"))
        fontes = [FONTES[f] for f in regra.get("fontes", [])]
        lotes = [(f, l, termo) for f, l in descoberta.fontes(regra.get("loja", "todas"))
                 if not fontes or f in fontes]
        for opcional in ("Promotech", "SetupBarato"):
            if opcional in fontes:
                lotes.append((opcional, opcional.lower(), termo))
        if "Boletando" in fontes:
            lotes.append(("Boletando", "boletando", termo))
        if regra.get("hardwarebarato") or "Hardware Barato" in fontes:
            lotes.append(("Hardware Barato", "hardwarebarato", modelo_hb(regra)))
        for fonte, loja, busca in lotes:
            chave = (fonte, loja, busca.casefold(), filtro.gpu, filtro.vram_gb)
            grupos.setdefault(chave, (busca, filtro, []))[2].append(regra)
    return grupos


def aceita(regra, titulo):
    if regra.get("cpu") and not cpu_matches(titulo, regra["cpu"]):
        return False
    if regra.get("ram") and not ram_matches(titulo, regra["ram"]):
        return False
    return (all(re.search(p, titulo, re.I) for p in regra.get("incluir", []))
            and not any(re.search(p, titulo, re.I) for p in regra.get("excluir", [])))


def faixa(regra, valor):
    for nome in ("alvo", "teto"):
        if nome in regra and valor <= centavos(regra[nome]):
            return nome
    return None if "alvo" in regra or "teto" in regra else "livre"