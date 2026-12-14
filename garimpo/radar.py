"""Estado local do radar. Nenhum acesso às tabelas do monitor ou ao Telegram."""
import sqlite3
import time
from contextlib import closing
from decimal import Decimal, ROUND_HALF_UP
from pathlib import Path

from .descoberta import Candidato, JANELA_HORAS, codigo_hb
from .telegram import brl, quantidade

SCHEMA = """
CREATE TABLE IF NOT EXISTS radar_ofertas (
    fonte TEXT NOT NULL, loja TEXT NOT NULL, codigo TEXT NOT NULL,
    titulo TEXT NOT NULL, link TEXT NOT NULL, centavos INTEGER NOT NULL,
    cupom TEXT NOT NULL, publicada INTEGER, primeira INTEGER NOT NULL,
    ultima INTEGER NOT NULL, vistas INTEGER NOT NULL, encerrada INTEGER,
    PRIMARY KEY (fonte, loja, codigo)
);
CREATE TABLE IF NOT EXISTS radar_eventos (
    id INTEGER PRIMARY KEY, ts INTEGER NOT NULL,
    fonte TEXT NOT NULL, loja TEXT NOT NULL, codigo TEXT NOT NULL,
    tipo TEXT NOT NULL, centavos INTEGER NOT NULL, anterior INTEGER,
    cupom TEXT NOT NULL, cupom_anterior TEXT, titulo TEXT NOT NULL,
    notificado_em INTEGER
);
"""


def _abrir(path: str):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    return sqlite3.connect(path, timeout=10)


def registrar(path: str, itens: list[Candidato], encerradas=()) -> dict[Candidato, str]:
    with closing(_abrir(path)) as db, db:
        db.executescript(SCHEMA)
        db.execute("BEGIN IMMEDIATE")
        return _registrar(db, itens, encerradas)


def _migrar_ml(db, itens):
    # A antiga chave só distinguia o caminho. O último link salvo identifica
    # a publicação sobrevivente. Nunca atribuir seu histórico ao primeiro da lista.
    caminhos = {codigo_hb(i.link, legado=True) for i in itens
                if i.fonte == "Hardware Barato" and i.loja == "mercadolivre"}
    for antigo in caminhos:
        chave = ("Hardware Barato", "mercadolivre", antigo)
        where = " WHERE fonte=? AND loja=? AND codigo=?"
        row = db.execute("SELECT link FROM radar_ofertas" + where, chave).fetchone()
        if not row:
            continue
        novo = codigo_hb(row[0])
        if novo == antigo or db.execute("SELECT 1 FROM radar_ofertas" + where, (*chave[:2], novo)).fetchone():
            continue
        db.execute("UPDATE radar_ofertas SET codigo=?" + where, (novo, *chave))
        db.execute("UPDATE radar_eventos SET codigo=?" + where, (novo, *chave))
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='radar_destaques'").fetchone():
            db.execute("UPDATE radar_destaques SET codigo=?" + where, (novo, *chave))


def _registrar(db, itens, encerradas, eventos=None):
    """Grava um lote dentro da transação do chamador."""
    resultado = {}
    agora = int(time.time())
    _migrar_ml(db, itens)
    ativas = {(c.fonte, c.loja, c.codigo) for c in itens}
    for chave in set(encerradas) - ativas:
        alteradas = db.execute("""UPDATE radar_ofertas SET encerrada=? WHERE fonte=? AND loja=?
                                   AND codigo=? AND encerrada IS NULL""", (agora, *chave))
        if alteradas.rowcount:
            db.execute("""INSERT INTO radar_eventos
                          (ts, fonte, loja, codigo, tipo, centavos, cupom, titulo)
                          SELECT ?, fonte, loja, codigo, 'encerrada', centavos, cupom, titulo
                          FROM radar_ofertas WHERE fonte=? AND loja=? AND codigo=?""", (agora, *chave))
    for item in itens:
        chave = (item.fonte, item.loja, item.codigo)
        preco = int((Decimal(str(item.preco)) * 100).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        publicada = int(item.publicado.timestamp()) if item.publicado else None
        row = db.execute("""SELECT centavos, cupom, encerrada FROM radar_ofertas
                            WHERE fonte=? AND loja=? AND codigo=?""", chave).fetchone()
        anterior, cupom, encerrada = row or (None, None, None)
        mudancas = []
        if row is None:
            mudancas.append("nova")
        else:
            if encerrada is not None:
                mudancas.append("reaberta")
            if anterior is not None and preco != anterior:
                mudancas.append("queda" if preco < anterior else "alta")
            if cupom != item.cupom:
                mudancas.append("cupom")
        tipo = "+".join(mudancas) or "repetida"
        db.execute("""INSERT INTO radar_ofertas
                      (fonte, loja, codigo, titulo, link, centavos, cupom, publicada, primeira, ultima, vistas)
                      VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1)
                      ON CONFLICT(fonte, loja, codigo) DO UPDATE SET
                        titulo=excluded.titulo, link=excluded.link, centavos=excluded.centavos,
                        cupom=excluded.cupom, publicada=excluded.publicada,
                        encerrada=NULL, ultima=excluded.ultima, vistas=radar_ofertas.vistas+1""",
                   (*chave, item.titulo, item.link, preco, item.cupom, publicada, agora, agora))
        if tipo != "repetida":
            cursor = db.execute("""INSERT INTO radar_eventos
                          (ts, fonte, loja, codigo, tipo, centavos, anterior, cupom, cupom_anterior, titulo)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                       (agora, *chave, tipo, preco, anterior, item.cupom, cupom, item.titulo))
            if eventos is not None:
                eventos[item] = cursor.lastrowid
        resultado[item] = tipo
    return resultado

def _hora(ts):
    return time.strftime("%d/%m/%Y %H:%M:%S", time.localtime(ts))


def mostrar(path: str, historico: bool) -> None:
    """Consulta local sem criar arquivo, tabelas ou eventos."""
    arquivo = Path(path).resolve()
    if not arquivo.exists():
        print("Radar sem registros.")
        return
    tabela = "radar_eventos" if historico else "radar_ofertas"
    ordem = "id DESC" if historico else "ultima DESC, loja, codigo"
    with closing(sqlite3.connect(arquivo.as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone():
            print("Radar sem registros.")
            return
        rows = db.execute(f"SELECT * FROM {tabela} ORDER BY {ordem} LIMIT 50").fetchall()
    print(f"Radar: {quantidade(len(rows), 'registro recente', 'registros recentes')} (limite 50). Preços anunciados, não confirmados.")
    agora = int(time.time())
    for row in rows:
        origem = f"{row['loja']} via {row['fonte']} #{row['codigo']}"
        valor = brl(row['centavos'] / 100)
        cupom = row['cupom'] or '—'
        if historico:
            if row['anterior'] is not None:
                valor = f"{brl(row['anterior'] / 100)} → {valor}"
            if 'cupom' in row['tipo']:
                cupom = f"{row['cupom_anterior'] or '—'} → {cupom}"
            print(f"{_hora(row['ts'])} [{row['tipo']}] {origem} | {valor} | cupom: {cupom} | {row['titulo']}")
        else:
            estado = "observada"
            if row['encerrada'] is not None:
                estado = "encerrada"
            elif row['publicada'] is not None and agora - row['publicada'] > JANELA_HORAS * 3600:
                estado = "fora da janela"
            elif agora - row['ultima'] > 24 * 3600:
                estado = "desatualizada"
            print(f"{_hora(row['ultima'])} [{estado}] {origem} | {valor} | cupom: {cupom} | "
                  f"{row['titulo']} | {row['link']}")