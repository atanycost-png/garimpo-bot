#!/bin/sh
# Executar no host, na raiz da cópia de testes. Não iniciar serviços Compose.
set -eu
umask 077
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
printf 'P3.4 | versão: '
git rev-parse --short HEAD
case "${1:-}" in
  --fixture)
    cp config.example.yaml "$work/config.yaml"
    python3 -c 'import sqlite3,sys; db=sqlite3.connect(sys.argv[1]);db.execute("CREATE TABLE meta(chave TEXT PRIMARY KEY,valor TEXT)");db.execute("INSERT INTO meta VALUES (?,?)", ("teste","ok"));db.commit();db.close()' "$work/copia.db"
    ;;
  '')
    origem=$(docker inspect --type container -f '{{range .Mounts}}{{if eq .Destination "/app/data"}}{{.Source}}{{end}}{{end}}' garimpo)
    cfg=$(docker inspect --type container -f '{{range .Mounts}}{{if eq .Destination "/app/config.yaml"}}{{.Source}}{{end}}{{end}}' garimpo)
    if [ -z "$origem" ] || [ ! -f "$origem/garimpo.db" ] || [ ! -f "$cfg" ]; then
      echo 'Não identifiquei banco ou config do contêiner garimpo. Teste interrompido.'; exit 1
    fi
    python3 - "$origem/garimpo.db" "$cfg" "$work" <<'PY'
import shutil, sqlite3, sys, time
from contextlib import closing
from pathlib import Path
source, config, tmp = map(Path, sys.argv[1:])
if source.resolve() == (Path.cwd()/'data/garimpo.db').resolve() or config.resolve() == (Path.cwd()/'config.yaml').resolve():
    sys.exit('A pasta atual compartilha dados com a origem. Use a cópia isolada de testes.')
if shutil.disk_usage(tmp).free < 3 * source.stat().st_size + 100_000_000:
    sys.exit('Espaço temporário insuficiente.')
shutil.copyfile(config, tmp/'config.yaml')
inicio = time.monotonic()
def prazo(*args):
    if time.monotonic()-inicio > 180:
        raise TimeoutError('Backup SQLite excedeu 180 s')
with closing(sqlite3.connect(source.resolve().as_uri()+'?mode=ro',uri=True)) as src, closing(sqlite3.connect(tmp/'copia.db')) as dst:
    src.backup(dst,pages=256,progress=prazo)
print('Cópia SQLite online concluída. Origem aberta somente para leitura.')
PY
    ;;
  *) echo 'Uso: sh scripts/teste-p34.sh'; exit 2;;
esac
docker build -q -t garimpo-teste:p34 .
docker run --rm --network none --user "$(id -u):$(id -g)"   -v "$PWD/config.example.yaml:/app/config.example.yaml:ro" -v "$PWD/scripts:/app/scripts:ro" -v "$PWD/tests:/app/tests:ro" garimpo-teste:p34 python -m unittest discover -s tests -q
docker run --rm -i --network none --user "$(id -u):$(id -g)"   -v "$work:/ensaio" garimpo-teste:p34 python - /ensaio < scripts/validar-p34.py
if [ "${1:-}" != --fixture ]; then
  docker run --rm -i garimpo-teste:p34 sh -s < scripts/teste-p333.sh
fi
echo 'P3.4 | roteiro concluído; conferir também a saúde das consultas.'
