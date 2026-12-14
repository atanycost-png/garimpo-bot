"""Apresentação de ofertas sem fundir identidades de publicação."""
import html
import time
import re
from collections import defaultdict

from . import descoberta
from .hardware import cpu_matches
from .telegram import brl, Telegram

_CPU = re.compile(r"\b(?:ryzen\s*[3579]|i[3579]|core ultra [3579])[ -]+\d{3,5}[a-z0-9]*\b", re.I)
_BOX = re.compile(r"\b(?:BX[0-9]{5}[A-Z0-9]{4,12}|100-100[0-9]{6}BOX)\b", re.I)


def identidade(item):
    gpu = descoberta.assinatura(item)
    if gpu:
        return gpu[1:]
    codigos = set(_BOX.findall(item.titulo.upper()))
    if len(codigos) != 1 or descoberta._USADO.search(item.titulo) or re.search(r"\b(?:oem|tray)\b", item.titulo, re.I):
        return None
    cpu = _CPU.search(item.titulo)
    if cpu and cpu_matches(item.titulo, cpu[0]):
        return re.sub(r"[ -]", "", cpu[0].lower()), codigos.pop()
    return None


def grupos(itens):
    lotes = defaultdict(list)
    for item in sorted(itens, key=lambda i: i.preco):
        chave = identidade(item) or (item.fonte, item.loja, item.codigo)
        lotes[chave].append(item)
    for lote in lotes.values():
        if len({i.loja for i in lote}) > 1:
            yield lote
        else:
            for item in lote:
                yield [item]


def titulo(item):
    chave = identidade(item)
    if chave and isinstance(chave[0], str):
        cpu = _CPU.search(item.titulo)
        if cpu:
            return html.escape(f"{cpu[0]} · {chave[1]}")
    if len(item.titulo) <= 100:
        return html.escape(item.titulo)
    return html.escape(item.titulo[:70] + "… " + (chave[1] if chave else item.titulo[-25:]))


def linha(item):
    preco = brl(item.preco)
    cupom = f" · cupom {html.escape(item.cupom[:60])}" if item.cupom else ""
    origem = html.escape(f"{item.loja} via {item.fonte}")
    url = html.escape(item.link)
    if len(url) < 900:
        origem = f'<a href="{url}">{origem}</a>'
    return f"{preco} · {origem}{cupom}"


def mensagens(lote, reservados, individual):
    if len(lote) == 1:
        item = lote[0]
        row, nivel = reservados[item]
        yield individual(row, nivel), [item]
        return
    topo = ("📡 <b>Radar · mesmo modelo</b>\n" + titulo(lote[0]) +
            "\n⚠️ Preços anunciados; confirme estoque, vendedor e condições.")
    texto, bloco = topo, []
    for item in lote:
        row, nivel = reservados[item]
        detalhe = row['tipo'] + (f" · {nivel}" if nivel != "livre" else "")
        if row['anterior'] and row['anterior'] != row['centavos']:
            detalhe += f" · antes {brl(row['anterior']/100)}"
        nova = f"\n{linha(item)} · {detalhe}"
        if len(texto + nova) > Telegram.LIMITE:
            yield texto, bloco
            texto, bloco = topo, []
        texto += nova
        bloco.append(item)
    yield texto, bloco

def resumo(db):
    linhas = ["\n📡 <b>Radar de hoje</b> · preços anunciados, não confirmados"]
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='radar_destaques'").fetchone():
        return linhas + ["Aguardando a primeira coleta automática."]
    limite = int(time.time()) - descoberta.JANELA_HORAS * 3600
    rows = db.execute("""SELECT o.loja, o.fonte, o.codigo, o.titulo, o.centavos, o.link, o.cupom
                         FROM radar_ofertas o JOIN radar_destaques d USING(fonte,loja,codigo)
                         WHERE o.encerrada IS NULL AND o.ultima=d.ts AND o.centavos=d.centavos
                         AND o.cupom=d.cupom AND (o.publicada IS NULL OR o.publicada>=?)
                         AND date(d.ts,'unixepoch','localtime')=? ORDER BY o.centavos""",
                      (limite, time.strftime("%Y-%m-%d")))
    itens = [descoberta.Candidato(loja, fonte, codigo, nome, preco / 100, link, cupom=cupom)
             for loja, fonte, codigo, nome, preco, link, cupom in rows]
    if not itens:
        return linhas + ["Sem anúncios elegíveis observados hoje."]
    lotes = list(grupos(itens))
    for lote in lotes[:5]:
        linhas.append(f"<b>{titulo(lote[0])}</b>")
        linhas.extend(linha(item) for item in lote[:3])
        if len(lote) > 3:
            linhas.append(f"+{len(lote) - 3} na lista do radar")
    if len(lotes) > 5:
        linhas.append(f"+{len(lotes) - 5} grupos na lista do radar")
    return linhas