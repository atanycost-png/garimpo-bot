"""Coleta opcional do radar; notificações independentes das ofertas confirmadas."""
import html
import json
import logging
import os
import re
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import requests

from . import descoberta, painel, regras_radar as regras
from .radar import _hora, SCHEMA, _abrir, _registrar
from .telegram import Telegram, brl, quantidade

log = logging.getLogger("garimpo.radar")

AUTO = """
CREATE TABLE IF NOT EXISTS radar_destaques (
    fonte TEXT, loja TEXT, codigo TEXT, ts INTEGER, centavos INTEGER, cupom TEXT,
    PRIMARY KEY (fonte, loja, codigo)
);
CREATE TABLE IF NOT EXISTS radar_saude (
    consulta TEXT PRIMARY KEY, tentativa INTEGER NOT NULL, sucesso INTEGER,
    estado TEXT NOT NULL, quantidade INTEGER, falhas INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS radar_por_publicacao ON radar_eventos(fonte, loja, codigo, id);
CREATE TABLE IF NOT EXISTS radar_inicializado (consulta TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS radar_pendentes (
    evento INTEGER PRIMARY KEY,
    reserva INTEGER NOT NULL DEFAULT 0
);
"""


def registrar_saude(db, chave, quantidade=None, erro=None):
    agora = int(time.time())
    estado = erro or ("ok" if quantidade else "vazio")
    with db:
        db.execute("""INSERT INTO radar_saude VALUES (?, ?, ?, ?, ?, ?)
                      ON CONFLICT(consulta) DO UPDATE SET tentativa=excluded.tentativa,
                      sucesso=COALESCE(excluded.sucesso, radar_saude.sucesso),
                      estado=excluded.estado, quantidade=excluded.quantidade,
                      falhas=CASE WHEN excluded.sucesso IS NULL THEN radar_saude.falhas+1 ELSE 0 END""",
                   (chave, agora, None if erro else agora, estado, quantidade, int(bool(erro))))


def rotulo(fonte, loja, termo, gpu, vram):
    origem = fonte if loja == "hardwarebarato" else f"{fonte}/{loja}"
    nome = gpu or termo
    if gpu and vram:
        nome += f" {vram}GB"
    return f"{origem} | {nome}"


def saude_radar(db, *, radar=None):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE name='radar_saude'").fetchone():
        return []
    ativas = regras.consultas(radar.buscas) if radar and radar.ativo else {}
    resultado = []
    for chave, ts, sucesso, estado, n, falhas in db.execute(
            "SELECT * FROM radar_saude ORDER BY falhas DESC, tentativa DESC, consulta"):
        consulta = tuple(json.loads(chave))
        nome = rotulo(*consulta)
        total = quantidade(n, "oferta") if n is not None else "—"
        linha = (f"{nome} | {estado} | {total} | falhas={falhas} | "
                 f"tentativa={_hora(ts)} | sucesso={_hora(sucesso) if sucesso else 'nunca'}")
        if radar is not None:
            linha = "Radar | " + linha
            if consulta not in ativas:
                linha = "Inativa | " + linha
                falhas = 0
        resultado.append((falhas, linha))
    return resultado


def mostrar_saude(path):
    arquivo = Path(path).resolve()
    linhas = []
    if arquivo.is_file():
        with closing(sqlite3.connect(arquivo.as_uri() + "?mode=ro", uri=True)) as db:
            linhas = saude_radar(db)
    if not linhas:
        print("Radar automático sem consultas.")
    for _, linha in linhas:
        print(linha)


def mensagem(row, nivel="livre"):
    def seguro(valor):
        return html.escape(valor[:220])

    texto = [f"📡 <b>Radar · {row['tipo']}</b> — {seguro(row['loja'])} via {seguro(row['fonte'])}",
             f'<a href="{html.escape(row["link"])}">{seguro(row["titulo"])}</a>']
    preco = brl(row["centavos"] / 100)
    if row["anterior"] is not None and row["anterior"] != row["centavos"]:
        preco = f"{brl(row['anterior'] / 100)} → {preco}"
    texto.append(f"Preço anunciado: {preco}")
    if nivel != "livre":
        texto.append(f"Dentro do {nivel} de referência do radar")
    if row["cupom"]:
        texto.append(f"Cupom anunciado: <code>{seguro(row['cupom'])}</code>")
    texto.append("⚠️ Preço, vendedor e estoque não confirmados na loja.")
    return "\n".join(texto)


class Radar:
    def __init__(self, cfg, path, headers):
        if not isinstance(cfg, dict):
            raise SystemExit("radar: esperado um mapa de configuração")
        for campo in ("ativo", "alertar_novas", "alertar_altas", "alertar_quedas",
                      "alertar_cupons", "avisar_primeira_rodada", "incluir_no_resumo"):
            if campo in cfg and not isinstance(cfg[campo], bool):
                raise SystemExit(f"radar.{campo}: use true ou false sem aspas")
        self.dias = cfg.get("historico_dias", 90)
        if type(self.dias) is not int or not 1 <= self.dias <= 36500:
            raise SystemExit("radar.historico_dias: use um inteiro de 1 a 36500")
        self.ultima_limpeza = None
        self.pausa_comparadores: dict[str, float] = {}
        self.pausa_promobit: dict[str, tuple[float, int]] = {}
        minutos = cfg.get("intervalo_minutos", 15)
        percentual = cfg.get("queda_minima_percentual", 3)
        if type(minutos) is not int or not 1 <= minutos <= 1440:
            raise SystemExit("radar.intervalo_minutos: use um inteiro de 1 a 1440")
        if type(percentual) not in (float, int) or not 0 <= percentual <= 100:
            raise SystemExit("radar.queda_minima_percentual: use um número de 0 a 100")
        self.cfg, self.path, self.headers = cfg, path, headers
        self.ativo = cfg.get("ativo", False)
        self.intervalo = minutos * 60
        self.buscas = cfg.get("buscas", [])

        if not isinstance(self.buscas, list) or (self.ativo and not self.buscas):
            raise SystemExit("radar.buscas: informe uma lista de buscas")
        for regra in self.buscas:
            if (not isinstance(regra, dict) or not isinstance(regra.get("termo"), str)
                    or not descoberta._normalizar(regra["termo"])
                    or regra.get("loja", "todas") not in ("todas", "hardwarebarato", "boletando", "promotech", "setupbarato", *descoberta.PROMOBIT)
                    or not isinstance(regra.get("hardwarebarato", False), bool)
                    or set(regra) - {"termo", "loja", "gpu", "vram_gb", "hardwarebarato",
                                     "incluir", "excluir", "fontes", "alvo", "teto", "cpu", "ram"}):
                raise SystemExit("radar.buscas: confira termo, loja, gpu e vram_gb")
            try:
                regras.validar(regra)
                if regra.get("hardwarebarato"):
                    if regra.get("loja", "todas") != "todas":
                        raise ValueError("hardwarebarato automático requer loja: todas")
                    regras.modelo_hb(regra)
            except (ValueError, TypeError, AttributeError, re.error) as exc:
                raise SystemExit(f"radar.buscas: {exc}") from exc

    def loop(self):
        while self.ativo:
            try:
                self.rodada()
            except Exception as exc:
                log.error("Erro na rodada do radar (%s)", type(exc).__name__)
            time.sleep(self.intervalo)

    def elegivel(self, row):
        eventos = row["tipo"].split("+")
        if "nova" in eventos or "reaberta" in eventos:
            return self.cfg.get("alertar_novas", True)
        if "cupom" in eventos and row["cupom"] and self.cfg.get("alertar_cupons", True):
            return True
        if "alta" in eventos:
            return self.cfg.get("alertar_altas", False)
        if "queda" in eventos and self.cfg.get("alertar_quedas", True):
            queda = 100 * (row["anterior"] - row["centavos"])
            return queda >= self.cfg.get("queda_minima_percentual", 3) * row["anterior"]
        return False

    def rodada(self, *, simular=False):
        if not self.ativo:
            return
        with closing(_abrir(self.path)) as db, requests.Session() as session:
            db.row_factory = sqlite3.Row
            db.executescript(SCHEMA + AUTO)
            tg = Telegram(session, os.getenv("TELEGRAM_TOKEN"),
                          os.getenv("TELEGRAM_RADAR_CHAT_ID") or os.getenv("TELEGRAM_CHAT_ID"))
            if simular:
                tg = None
            lotes = {}
            paginas = {}
            for chave_consulta, (termo, filtro, grupo) in regras.consultas(self.buscas).items():
                fonte, loja = chave_consulta[:2]
                if fonte == "Promobit" and time.monotonic() < self.pausa_promobit.get(loja, (0, 0))[0]:
                    continue
                if time.monotonic() < self.pausa_comparadores.get(fonte, 0):
                    continue
                chave = json.dumps(chave_consulta)
                try:
                    itens, fim = descoberta.consultar(fonte, loja, termo, self.headers, filtro, paginas=paginas)
                except (ValueError, requests.RequestException) as exc:
                    status = getattr(getattr(exc, "response", None), "status_code", None)
                    if fonte in ('Promotech', 'SetupBarato') and status in (403, 429, 503):
                        self.pausa_comparadores[fonte] = time.monotonic() + 1800
                    registrar_saude(db, chave, erro=f"HTTP {status}" if status else type(exc).__name__)
                    log.warning("Radar %s/%s: consulta falhou (%s)", fonte, loja, type(exc).__name__)
                    continue
                correspondencias = {item: [r for r in grupo if regras.aceita(r, item.titulo)] for item in itens}
                itens = [item for item, filtros in correspondencias.items() if filtros]
                registrar_saude(db, chave, len(itens))
                log.info("Radar %s: %s", rotulo(*chave_consulta), quantidade(len(itens), "candidato"))
                lotes[chave] = ([(item, correspondencias[item]) for item in itens], fim)
            # A página é compartilhada. Contar um bloqueio por loja, não por termo.
            for loja, pagina in paginas.items():
                status = getattr(getattr(pagina, "response", None), "status_code", None)
                if status in (403, 429, 503):
                    anterior = self.pausa_promobit.get(loja, (0, 0))[1]
                    pausa = min(3600, max(1800, anterior * 2))
                    self.pausa_promobit[loja] = (time.monotonic() + pausa, pausa)
                    log.warning("Promobit/%s: HTTP %s, pausa de %d min", loja, status, pausa // 60)
                elif not isinstance(pagina, Exception):
                    self.pausa_promobit.pop(loja, None)
            self.processar(db, lotes, tg)
            hoje = time.strftime("%Y-%m-%d")
            if not simular and self.ultima_limpeza != hoje:
                self.limpar(db)
                self.ultima_limpeza = hoje

    def limpar(self, db):
        agora = int(time.time())
        corte = agora - self.dias * 86400
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("""DELETE FROM radar_pendentes WHERE reserva<=? AND evento IN (
                          SELECT e.id FROM radar_eventos e JOIN radar_ofertas o USING(fonte, loja, codigo)
                          WHERE o.ultima<? OR o.encerrada IS NOT NULL)""", (agora, corte))
            db.execute("""DELETE FROM radar_eventos WHERE ts<? AND id NOT IN
                          (SELECT evento FROM radar_pendentes)""", (corte,))
            db.execute("""DELETE FROM radar_ofertas WHERE ultima<? AND COALESCE(encerrada,0)<?
                          AND NOT EXISTS (SELECT 1 FROM radar_eventos e WHERE e.fonte=radar_ofertas.fonte
                          AND e.loja=radar_ofertas.loja AND e.codigo=radar_ofertas.codigo)""", (corte, corte))
            db.execute("DELETE FROM radar_destaques WHERE ts<?", (agora - 86400,))
            db.execute("DELETE FROM radar_saude WHERE tentativa<?", (corte,))
            db.execute("DELETE FROM radar_inicializado WHERE consulta NOT IN (SELECT consulta FROM radar_saude)")

    def processar(self, db, lotes, tg):
        eventos, atuais, correspondencias, regras_atuais = {}, {}, {}, {}
        encerradas = set()
        with db:
            db.execute("BEGIN IMMEDIATE")
            for chave, (lote, fim) in lotes.items():
                primeira = db.execute("INSERT OR IGNORE INTO radar_inicializado VALUES (?)", (chave,)).rowcount
                avisar = not primeira or self.cfg.get("avisar_primeira_rodada", False)
                encerradas.update(fim)
                for item, filtros in lote:
                    # Uma observação por publicação; a última leitura prevalece se o preço mudou.
                    atuais[item.fonte, item.loja, item.codigo] = item
                    regras_atuais.setdefault(item, []).extend(filtros)
                    if avisar:
                        correspondencias.setdefault(item, []).extend(filtros)
            itens = list(atuais.values())
            _registrar(db, itens, encerradas, eventos)
            for chave_item, item in atuais.items():
                row = db.execute("SELECT ultima, centavos, cupom FROM radar_ofertas WHERE fonte=? AND loja=? AND codigo=?",
                                 chave_item).fetchone()
                if any(regras.faixa(r, row["centavos"]) for r in regras_atuais[item]):
                    db.execute("INSERT OR REPLACE INTO radar_destaques VALUES (?,?,?,?,?,?)", (*chave_item, *row))
                else:
                    db.execute("DELETE FROM radar_destaques WHERE fonte=? AND loja=? AND codigo=?", chave_item)
            db.execute("""DELETE FROM radar_pendentes WHERE evento IN (
                          SELECT e.id FROM radar_pendentes p JOIN radar_eventos e ON e.id=p.evento
                          WHERE EXISTS (SELECT 1 FROM radar_eventos n WHERE n.fonte=e.fonte
                                        AND n.loja=e.loja AND n.codigo=e.codigo AND n.id>e.id))""")
            for item, evento in eventos.items():
                row = db.execute("SELECT * FROM radar_eventos WHERE id=?", (evento,)).fetchone()
                if self.nivel(row, correspondencias.get(item, [])):
                    db.execute("INSERT INTO radar_pendentes(evento) VALUES (?)", (evento,))
        reservados, duplicados, vistos = {}, {}, {}
        for item in itens:
            if item not in correspondencias:
                continue
            reserva = self.pendente(db, item, correspondencias[item])
            if not reserva:
                continue
            row, nivel = reserva
            identidade = descoberta.assinatura(item)
            chave = (identidade, row["centavos"], row["cupom"], row["tipo"], row["anterior"], row["cupom_anterior"])
            outro = vistos.get(chave)
            if identidade and outro and outro.fonte != item.fonte:
                duplicados.setdefault(outro, []).append(row["id"])
                continue
            vistos[chave] = item
            reservados[item] = reserva
        for lote in painel.grupos(reservados):
            for texto, bloco in painel.mensagens(lote, reservados, mensagem):
                ids = [reservados[item][0]["id"] for item in bloco]
                extras = [codigo for item in bloco for codigo in duplicados.get(item, [])]
                self.entregar(db, tg, texto, ids, extras)

    def nivel(self, row, filtros):
        niveis = set()
        for regra in filtros:
            nivel = regras.faixa(regra, row["centavos"])
            if nivel is None:
                continue
            cruzou = ("queda" in row["tipo"] and self.cfg.get("alertar_quedas", True)
                      and nivel != regras.faixa(regra, row["anterior"]))
            if cruzou or self.elegivel(row):
                niveis.add(nivel)
        return next((n for n in ("alvo", "teto", "livre") if n in niveis), None)

    def pendente(self, db, item, filtros):
        row = db.execute("""SELECT e.*, o.link FROM radar_eventos e
                          JOIN radar_ofertas o USING(fonte, loja, codigo)
                          JOIN radar_pendentes p ON p.evento=e.id
                          WHERE e.fonte=? AND e.loja=? AND e.codigo=? AND o.encerrada IS NULL
                          AND e.notificado_em IS NULL AND p.reserva<=?
                          AND e.id=(SELECT MAX(id) FROM radar_eventos WHERE fonte=e.fonte
                                    AND loja=e.loja AND codigo=e.codigo)""",
                         (item.fonte, item.loja, item.codigo, time.time())).fetchone()
        nivel = self.nivel(row, filtros) if row else None
        if not nivel:
            return
        return row, nivel

    def entregar(self, db, tg, texto, ids, extras):
        if tg is None:
            print("[SIMULAÇÃO]", texto)
            return
        # Reserva atômica somente quando o bloco estiver pronto. Um concorrente
        # pode ter entregue ou invalidado parte do lote durante a coleta.
        agora = time.time()
        prazo = int(agora) + 120
        with db:
            db.execute("BEGIN IMMEDIATE")
            for codigo in ids + extras:
                alterado = db.execute("""UPDATE radar_pendentes SET reserva=? WHERE evento=? AND reserva<=?
                    AND EXISTS (SELECT 1 FROM radar_eventos e JOIN radar_ofertas o USING(fonte,loja,codigo)
                        WHERE e.id=evento AND e.notificado_em IS NULL AND o.encerrada IS NULL
                        AND NOT EXISTS (SELECT 1 FROM radar_eventos n WHERE n.fonte=e.fonte
                            AND n.loja=e.loja AND n.codigo=e.codigo AND n.id>e.id))""", (prazo, codigo, agora))
                if not alterado.rowcount:
                    db.rollback()
                    return
        try:
            ok = tg.send(texto)
        except requests.RequestException as exc:
            log.warning("Falha no Telegram do radar (%s)", type(exc).__name__)
            ok = False
        if not ok:
            log.warning("Radar: entrega não confirmada; mantendo pendência")
        with db:
            todos = [(codigo, prazo) for codigo in ids + extras]
            if ok:
                db.executemany("UPDATE radar_eventos SET notificado_em=? WHERE id=?",
                               [(int(time.time()), codigo) for codigo in ids])
                db.executemany("DELETE FROM radar_pendentes WHERE evento=? AND reserva=?", todos)
            else:
                db.executemany("UPDATE radar_pendentes SET reserva=0 WHERE evento=? AND reserva=?", todos)