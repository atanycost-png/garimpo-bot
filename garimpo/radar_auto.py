"""Coleta opcional do radar; notificações independentes das ofertas confirmadas."""
import html
import json
import logging
import os
import sqlite3
import time
from contextlib import closing

import requests

from . import descoberta
from .models import Product
from .radar import SCHEMA, _abrir, _registrar
from .telegram import Telegram, brl

log = logging.getLogger("garimpo.radar")

AUTO = """
CREATE INDEX IF NOT EXISTS radar_por_publicacao ON radar_eventos(fonte, loja, codigo, id);
CREATE TABLE IF NOT EXISTS radar_inicializado (consulta TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS radar_pendentes (
    evento INTEGER PRIMARY KEY,
    reserva INTEGER NOT NULL DEFAULT 0
);
"""


def mensagem(row):
    def seguro(valor):
        return html.escape(valor[:220])

    texto = [f"📡 <b>Radar · {row['tipo']}</b> — {seguro(row['loja'])} via {seguro(row['fonte'])}",
             f'<a href="{html.escape(row["link"])}">{seguro(row["titulo"])}</a>']
    preco = brl(row["centavos"] / 100)
    if row["anterior"] is not None and row["anterior"] != row["centavos"]:
        preco = f"{brl(row['anterior'] / 100)} → {preco}"
    texto.append(f"Preço anunciado: {preco}")
    if row["cupom"]:
        texto.append(f"Cupom anunciado: <code>{seguro(row['cupom'])}</code>")
    texto.append("⚠️ Preço, vendedor e estoque não confirmados na loja.")
    return "\n".join(texto)


class Radar:
    def __init__(self, cfg, path, headers):
        if not isinstance(cfg, dict):
            raise SystemExit("radar: esperado um mapa de configuração")
        for campo in ("ativo", "alertar_novas", "alertar_altas", "alertar_quedas",
                      "alertar_cupons", "avisar_primeira_rodada"):
            if campo in cfg and not isinstance(cfg[campo], bool):
                raise SystemExit(f"radar.{campo}: use true ou false sem aspas")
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
                    or regra.get("loja", "todas") not in ("todas", "hardwarebarato", *descoberta.PROMOBIT)
                    or set(regra) - {"termo", "loja", "gpu", "vram_gb"}):
                raise SystemExit("radar.buscas: confira termo, loja, gpu e vram_gb")
            try:
                Product("radar", regra["termo"], [], gpu=regra.get("gpu"), vram_gb=regra.get("vram_gb"))
            except (ValueError, TypeError, AttributeError) as exc:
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
            for regra in self.buscas:
                termo = regra["termo"].strip()
                filtro = Product("radar", termo, [], gpu=regra.get("gpu"), vram_gb=regra.get("vram_gb"))
                for fonte, loja in descoberta.fontes(regra.get("loja", "todas")):
                    try:
                        itens, fim = descoberta.consultar(fonte, loja, termo, self.headers, filtro)
                    except (ValueError, requests.RequestException) as exc:
                        log.warning("Radar %s/%s: consulta falhou (%s)", fonte, loja, type(exc).__name__)
                        continue
                    log.info("Radar %s/%s: %d candidatos para %s", fonte, loja, len(itens), termo)
                    chave = json.dumps([fonte, loja, termo.casefold(), filtro.gpu, filtro.vram_gb])
                    self.processar(db, chave, itens, fim, tg)

    def processar(self, db, chave, itens, encerradas, tg):
        eventos = {}
        with db:
            db.execute("BEGIN IMMEDIATE")
            primeira = db.execute("INSERT OR IGNORE INTO radar_inicializado VALUES (?)", (chave,)).rowcount
            _registrar(db, itens, encerradas, eventos)
            db.execute("""DELETE FROM radar_pendentes WHERE evento IN (
                          SELECT e.id FROM radar_pendentes p JOIN radar_eventos e ON e.id=p.evento
                          WHERE EXISTS (SELECT 1 FROM radar_eventos n WHERE n.fonte=e.fonte
                                        AND n.loja=e.loja AND n.codigo=e.codigo AND n.id>e.id))""")
            if not primeira or self.cfg.get("avisar_primeira_rodada", False):
                for evento in eventos.values():
                    row = db.execute("SELECT * FROM radar_eventos WHERE id=?", (evento,)).fetchone()
                    if self.elegivel(row):
                        db.execute("INSERT INTO radar_pendentes(evento) VALUES (?)", (evento,))
        for item in itens:
            self.entregar(db, item, tg)

    def entregar(self, db, item, tg):
        with db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""SELECT e.*, o.link FROM radar_eventos e
                              JOIN radar_ofertas o USING(fonte, loja, codigo)
                              JOIN radar_pendentes p ON p.evento=e.id
                              WHERE e.fonte=? AND e.loja=? AND e.codigo=? AND o.encerrada IS NULL
                              AND e.notificado_em IS NULL AND p.reserva<=?
                              AND e.id=(SELECT MAX(id) FROM radar_eventos WHERE fonte=e.fonte
                                        AND loja=e.loja AND codigo=e.codigo)""",
                             (item.fonte, item.loja, item.codigo, time.time())).fetchone()
            if not row or not self.elegivel(row):
                return
            db.execute("UPDATE radar_pendentes SET reserva=? WHERE evento=?", (int(time.time()) + 120, row['id']))
        if tg is None:
            print("[SIMULAÇÃO]", mensagem(row))
            return
        try:
            ok = tg.send(mensagem(row))
        except requests.RequestException as exc:
            log.warning("Falha no Telegram do radar (%s)", type(exc).__name__)
            ok = False
        with db:
            if ok:
                db.execute("UPDATE radar_eventos SET notificado_em=? WHERE id=?", (int(time.time()), row['id']))
                db.execute("DELETE FROM radar_pendentes WHERE evento=?", (row['id'],))
            else:
                db.execute("UPDATE radar_pendentes SET reserva=0 WHERE evento=?", (row['id'],))