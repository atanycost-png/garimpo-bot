"""Filtros conservadores de hardware, compartilhados entre monitor e radar."""
import re

_CPU = re.compile(
    r"\b(?:(?:AMD\s+)?Ryzen\s*([3579])|(?:Intel\s+)?(?:Core\s+)?i([3579])|"
    r"(?:Intel\s+)?Core\s+Ultra\s*([3579]))[\s-]+([0-9]{3,5}[a-z0-9]{0,4})\b", re.I)
_SISTEMA = re.compile(r"\b(?:pc|computador|notebook|laptop|workstation|kit|combo|upgrade|"
                      r"placa[ -]m[ãa]e|water[ -]?cooler|pasta t[eé]rmica|compat[ií]vel)\b", re.I)


def _modelo(match):
    ryzen, core, ultra, numero = match.groups()
    serie = f"ryzen-{ryzen}" if ryzen else f"core-i{core}" if core else f"core-ultra-{ultra}"
    return f"{serie}-{numero.lower()}"


def cpu_slug(cpu):
    match = _CPU.fullmatch(cpu.strip()) if isinstance(cpu, str) else None
    if not match:
        raise ValueError("cpu: use o modelo completo, ex.: Ryzen 7 5700X3D ou Core i5-12400F")
    return _modelo(match)


def cpu_matches(nome, cpu):
    if _SISTEMA.search(nome) or re.search(r"^\s*(?:air\s*)?cooler|\bcooler para\b|"
                                         r"[/+]\s*\d{4,5}[a-z]|\b(?:rtx|gtx)\s*\d", nome, re.I):
        return False
    nome = re.sub(r"(\d{3,5})[ -]+(X3D|XT|X|GT|G|KF|KS|K|F|T|HX|H|U)\b", r"\1\2", nome, flags=re.I)
    return {_modelo(m) for m in _CPU.finditer(nome)} == {cpu_slug(cpu)}

_MODULOS = re.compile(r"(?<!\d)(\d{1,2})\s*[x×]\s*(\d{1,4})\s*gb\b", re.I)
_PORTATIL = re.compile(r"\b(?:so[ -]?dimm|notebook|laptop)\b", re.I)
_MESA = re.compile(r"\b(?:desktop|u?dimm)\b", re.I)


def validar_ram(ram):
    if (not isinstance(ram, dict) or ram.get("tipo") not in ("DDR3", "DDR4", "DDR5")
            or "capacidade_gb" not in ram or ram.get("formato", "desktop") not in ("desktop", "notebook")
            or set(ram) - {"tipo", "capacidade_gb", "frequencia", "modulos", "formato"}):
        raise ValueError("ram: informe tipo DDR3/DDR4/DDR5, capacidade_gb e formato desktop/notebook opcional")
    for campo in ("capacidade_gb", "frequencia", "modulos"):
        if campo in ram and (type(ram[campo]) is not int or ram[campo] <= 0):
            raise ValueError(f"ram.{campo}: use inteiro positivo")
    if ram["capacidade_gb"] % ram.get("modulos", 1):
        raise ValueError("ram: capacidade total incompatível com os módulos")


def ram_matches(nome, ram):
    nome = re.sub(r"\b(\d+)\s*gb\s*[x×]\s*(\d+)\b", r"\2x\1GB", nome, flags=re.I)
    if re.match(r"\s*(?:notebook|laptop|desktop)\s+(?:gamer|acer|dell|asus|lenovo|hp)\b", nome, re.I):
        return False
    if _CPU.search(nome) or re.search(r"\b(?:pc gamer|computador|kit upgrade|placa[ -]m[ãa]e|"
                                      r"ssd|rtx|gtx|ryzen|gddr\d|bundle)\b", nome, re.I):
        return False
    if set(re.findall(r"\bddr[ -]?([0-9])\b", nome, re.I)) != {ram["tipo"][-1]}:
        return False
    kits = {(int(n), int(gb)) for n, gb in _MODULOS.findall(nome)}
    resto = _MODULOS.sub(" ", nome)
    totais = {int(gb) for gb in re.findall(r"(?<!\d)(\d{1,4})\s*gb\b", resto, re.I)}
    totais.update(n * gb for n, gb in kits)
    if totais != {ram["capacidade_gb"]} or len(kits) > 1:
        return False
    if "modulos" in ram and {n for n, _ in kits} != {ram["modulos"]}:
        return False
    if "frequencia" in ram:
        valores = re.findall(r"\b(\d{4,5})\s*(?:mhz|mt/s)\b|\bddr[ -]?\d[ -]+(\d{4,5})\b", nome, re.I)
        if {int(a or b) for a, b in valores} != {ram["frequencia"]}:
            return False
    if "formato" in ram:
        formatos = set()
        if _PORTATIL.search(nome):
            formatos.add("notebook")
        if _MESA.search(_PORTATIL.sub(" ", nome)):
            formatos.add("desktop")
        if formatos != {ram["formato"]}:
            return False
    return True