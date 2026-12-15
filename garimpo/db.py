from __future__ import annotations

import sqlite3
import statistics
import time

from .models import Offer

SCHEMA = """
CREATE TABLE IF NOT EXISTS observacoes (
    ts              INTEGER NOT NULL,
    dia             TEXT    NOT NULL,           -- AAAA-MM-DD (horário local)
    produto         TEXT    NOT NULL,           -- chave do config.yaml
    loja            TEXT    NOT NULL,
    codigo          TEXT    NOT NULL,
    nome            TEXT    NOT NULL,
    vendedor        TEXT,
    preco_avista    REAL    NOT NULL,
    preco_parcelado REAL    NOT NULL,
    url             TEXT,
    so_pix          INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_obs_prod_dia ON observacoes(produto, dia);

CREATE TABLE IF NOT EXISTS saude_lojas (
    produto TEXT NOT NULL,
    loja TEXT NOT NULL,
    tentativa INTEGER NOT NULL,
    sucesso INTEGER,
    estado TEXT NOT NULL,
    motivo TEXT,
    falhas INTEGER NOT NULL,
    consecutivas INTEGER NOT NULL,
    PRIMARY KEY (produto, loja)
);

CREATE TABLE IF NOT EXISTS meta (
    chave TEXT PRIMARY KEY,
    valor TEXT
);

CREATE TABLE IF NOT EXISTS alertas (
    produto  TEXT NOT NULL,
    loja     TEXT NOT NULL,
    codigo   TEXT NOT NULL,
    nivel    TEXT NOT NULL,
    preco    REAL NOT NULL,
    ts       INTEGER NOT NULL,
    PRIMARY KEY (produto, loja, codigo, nivel)
);
"""


class DB:
    def __init__(self, path: str):
        self.conn = sqlite3.connect(path)
        self.conn.executescript(SCHEMA)
        colunas = {r[1] for r in self.conn.execute("PRAGMA table_info(observacoes)")}
        if "so_pix" not in colunas:  # bancos criados antes dessa coluna existir
            self.conn.execute("ALTER TABLE observacoes ADD COLUMN so_pix INTEGER NOT NULL DEFAULT 0")
            self.conn.commit()

    def registrar_saude(self, produto: str, loja: str, estado: str, motivo: str | None) -> None:
        agora = int(time.time())
        falha = int(estado not in ("ok", "vazio"))
        with self.conn:
            self.conn.execute(
                """INSERT INTO saude_lojas
                   (produto, loja, tentativa, sucesso, estado, motivo, falhas, consecutivas)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(produto, loja) DO UPDATE SET
                     tentativa=excluded.tentativa, estado=excluded.estado, motivo=excluded.motivo,
                     sucesso=COALESCE(excluded.sucesso, saude_lojas.sucesso),
                     falhas=saude_lojas.falhas + excluded.falhas,
                     consecutivas=CASE WHEN excluded.falhas=0 THEN 0 ELSE saude_lojas.consecutivas+1 END""",
                (produto, loja, agora, None if falha else agora, estado, motivo, falha, falha),
            )

    def saude(self) -> list[dict]:
        cur = self.conn.cursor()
        cur.row_factory = sqlite3.Row
        return [dict(row) for row in cur.execute("SELECT * FROM saude_lojas ORDER BY loja, produto")]

    def save(self, produto: str, offers: list[Offer], ts: float | None = None) -> None:
        ts = int(ts or time.time())
        dia = time.strftime("%Y-%m-%d", time.localtime(ts))
        self.conn.executemany(
            """INSERT INTO observacoes
               (ts, dia, produto, loja, codigo, nome, vendedor, preco_avista, preco_parcelado, url, so_pix)
               VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
            [
                (ts, dia, produto, o.store, o.code, o.name, o.seller,
                 o.price_avista, o.price_parcelado, o.url, int(o.so_pix))
                for o in offers
            ],
        )
        self.conn.commit()

    def migrar_alertas(self, produto: str) -> None:
        # Antes de salvar a rodada: uma leitura nova não pode virar referência antiga.
        with self.conn:
            antigos = self.conn.execute("""SELECT loja,codigo,nivel,preco,ts FROM alertas
                        WHERE produto=? AND nivel IN ('alvo','teto')""", (produto,)).fetchall()
            for loja, codigo, nivel, preco, ts in antigos:
                chave = (produto, loja, codigo)
                obs = self.conn.execute("""SELECT preco_avista,preco_parcelado,so_pix FROM observacoes
                    WHERE produto=? AND loja=? AND codigo=? AND ts<=?
                    AND CASE WHEN so_pix THEN preco_avista ELSE preco_parcelado END=?
                    ORDER BY ts DESC,rowid DESC LIMIT 1""", (*chave, ts, preco)).fetchone()
                if obs:
                    vista, cartao, pix = obs
                    valores = {'avista': vista}
                    if not pix:
                        valores['parcelado'] = cartao
                    for modo, valor in valores.items():
                        self.conn.execute('INSERT OR IGNORE INTO alertas VALUES (?,?,?,?,?,?)',
                                          (*chave, f'{nivel}:{modo}', valor, ts))
                self.conn.execute('UPDATE alertas SET nivel=? WHERE produto=? AND loja=? AND codigo=? AND nivel=?',
                                  ('legado:' + nivel, *chave, nivel))

    def confirmar_alertas(self, produto, oferta, referencias):
        with self.conn:
            self.conn.executemany("""INSERT INTO alertas VALUES (?,?,?,?,?,?)
                ON CONFLICT(produto,loja,codigo,nivel) DO UPDATE SET preco=excluded.preco,ts=excluded.ts
                WHERE excluded.preco < alertas.preco""", [
                    (produto, oferta.store, oferta.code, chave, valor, int(time.time()))
                    for chave, valor in referencias.items()])

    def last_alert(self, produto: str, o: Offer, nivel: str) -> float | None:
        row = self.conn.execute(
            "SELECT preco FROM alertas WHERE produto=? AND loja=? AND codigo=? AND nivel=?",
            (produto, o.store, o.code, nivel),
        ).fetchone()
        return row[0] if row else None

    def mark_alert(self, produto: str, o: Offer, nivel: str, preco: float) -> None:
        self.conn.execute(
            "INSERT OR REPLACE INTO alertas VALUES (?,?,?,?,?,?)",
            (produto, o.store, o.code, nivel, preco, int(time.time())),
        )
        self.conn.commit()

    def clear_alerts_avista(self, produto: str, loja: str, codigo: str) -> None:
        # Sem informação de cartão, não concluir que saiu da faixa parcelada.
        with self.conn:
            self.conn.execute("""DELETE FROM alertas WHERE produto=? AND loja=? AND codigo=?
                                 AND nivel IN ('alvo:avista','teto:avista')""", (produto, loja, codigo))

    def clear_alerts(self, produto: str, loja: str, codigo: str) -> None:
        self.conn.execute(
            "DELETE FROM alertas WHERE produto=? AND loja=? AND codigo=?", (produto, loja, codigo)
        )
        self.conn.commit()

    def alerted_items(self, produto: str) -> set[tuple[str, str]]:
        rows = self.conn.execute("SELECT DISTINCT loja, codigo FROM alertas WHERE produto=?", (produto,))
        return {(r[0], r[1]) for r in rows}

    def prune(self, dias: int) -> int:
        """Apaga observações mais antigas que `dias` dias. Retorna quantas linhas saíram."""
        limite = time.strftime("%Y-%m-%d", time.localtime(time.time() - dias * 86400))
        cur = self.conn.execute("DELETE FROM observacoes WHERE dia < ?", (limite,))
        self.conn.commit()
        return cur.rowcount

    def get_meta(self, chave: str) -> str | None:
        row = self.conn.execute("SELECT valor FROM meta WHERE chave=?", (chave,)).fetchone()
        return row[0] if row else None

    def set_meta(self, chave: str, valor: str) -> None:
        self.conn.execute("INSERT OR REPLACE INTO meta VALUES (?,?)", (chave, valor))
        self.conn.commit()

    def min_ever(self, produto: str, campo: str = "preco_parcelado") -> float | None:
        filtro = " AND so_pix=0" if campo == "preco_parcelado" else ""
        row = self.conn.execute(
            f"SELECT MIN({campo}) FROM observacoes WHERE produto=?{filtro}", (produto,)
        ).fetchone()
        return row[0]

    def best_on(self, produto: str, dia: str, *, cartao: bool = False) -> dict | None:
        criterio = "AND so_pix=0 ORDER BY preco_parcelado" if cartao else "ORDER BY preco_avista"
        row = self.conn.execute(
            f"""SELECT loja, vendedor, preco_avista, preco_parcelado
                FROM observacoes WHERE produto=? AND dia=? {criterio}, ts DESC LIMIT 1""",
            (produto, dia),
        ).fetchone()
        if not row:
            return None
        return {"loja": row[0], "vendedor": row[1] or "", "valor": row[3] if cartao else row[2]}

    def stats(self, produto: str, dias: int = 30) -> dict | None:
        """Mediana e percentil 25 dos MENORES preços de cada dia."""
        desde = time.strftime("%Y-%m-%d", time.localtime(time.time() - dias * 86400))
        rows = self.conn.execute(
            """SELECT dia, MIN(preco_avista), MIN(CASE WHEN so_pix=0 THEN preco_parcelado END)
               FROM observacoes WHERE produto=? AND dia>=?
               GROUP BY dia ORDER BY dia""",
            (produto, desde),
        ).fetchall()
        if not rows:
            return None
        avista = [r[1] for r in rows]
        parcelado = [r[2] for r in rows if r[2] is not None]

        def p25(v):
            # "inclusive": o resultado fica sempre entre o menor e o maior valor
            # (o método padrão extrapola e pode dar um alvo abaixo de qualquer preço já visto)
            return statistics.quantiles(v, n=4, method="inclusive")[0] if len(v) >= 2 else v[0]

        return {
            "dias_com_dados": len(rows),
            "avista": {"min": min(avista), "p25": p25(avista), "mediana": statistics.median(avista)},
            "parcelado": {"min": min(parcelado), "p25": p25(parcelado), "mediana": statistics.median(parcelado)}
                         if parcelado else None,
            "dias_parcelado": len(parcelado),
        }