"""Executar somente na cópia temporária criada por teste-p34.sh."""
import sqlite3
import sys
import tempfile
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from garimpo.__main__ import Garimpo
from garimpo.radar import SCHEMA
from garimpo.radar_auto import AUTO


def contar(db, tabela):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tabela,)).fetchone():
        return 0
    return db.execute('SELECT COUNT(*) FROM ' + tabela).fetchone()[0]


def validar(pasta):
    origem = (pasta / 'copia.db').resolve().as_uri() + '?mode=ro'
    with tempfile.TemporaryDirectory(dir=pasta) as tmp:
        banco = str(Path(tmp) / 'restaurada.db')
        with closing(sqlite3.connect(origem, uri=True)) as src, closing(sqlite3.connect(banco)) as dst:
            assert src.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            tabelas = ('observacoes', 'alertas', 'meta', 'saude_lojas')
            antes = [contar(src, t) for t in tabelas]
            src.backup(dst)
        g = Garimpo(str(pasta / 'config.yaml'), banco)
        with closing(g.db.conn) as db, closing(g.session):
            db.executescript(SCHEMA + AUTO)
            for p in g.produtos:
                g.db.migrar_alertas(p.key)
                g.limits(p)
            g.montar_resumo()
            depois = [contar(db, t) for t in tabelas]
            assert antes[0] == depois[0] and antes[1] <= depois[1] and antes[2:] == depois[2:]
            assert db.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            print('Produtos:', len(g.produtos), '| radar configurado como ativo:', g.radar.ativo)
            print('Observações, alertas, meta, saúde antes/depois:', antes, depois)
            print('Integridade, restauração, migração, limites e montagem do resumo: OK')


try:
    with patch('requests.Session.request', side_effect=AssertionError('rede desativada')):
        validar(Path(sys.argv[1]))
except (Exception, SystemExit) as exc:
    sys.exit('Validação interrompida: ' + type(exc).__name__ + ' (conteúdo privado omitido)')
