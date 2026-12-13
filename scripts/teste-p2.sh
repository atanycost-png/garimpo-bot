#!/bin/sh
# Executar dentro do contêiner de teste. Nunca usa a configuração ou o SQLite de produção.
set -eu
work=$(mktemp -d)
export CONFIG="$work/config.yaml" DB_PATH="$work/p2.db" TELEGRAM_TOKEN='' TELEGRAM_CHAT_ID=''
cat > "$CONFIG" <<'YAML'
geral: {paginas: 1}
produtos:
  gpu:
    nome: RTX 5060 Ti 16 GB
    gpu: RTX 5060 Ti
    vram_gb: 16
    incluir: []
    buscas:
      amazon: ["rtx 5060 ti"]
      kabum: ["rtx 5060 ti"]
  ssd:
    nome: SSD Adata Legend 710
    incluir: ["legend 710"]
    urls:
      - https://powertecgaming.com.br/ssd-adata-m-2-256gb-legend-710-nvme-aleg-710-256gcs
  cooler:
    nome: Corsair Nautilus 360
    incluir: ["nautilus"]
    urls:
      - https://www.kabum.com.br/produto/688182
YAML
python -m garimpo once
python -m garimpo saude
python -m garimpo stats 30
python - <<'PY'
import os, sqlite3
with sqlite3.connect(os.environ['DB_PATH']) as db:
    print('=== Títulos aceitos ===')
    for loja, nome in db.execute('SELECT loja, nome FROM observacoes ORDER BY produto, loja, nome'):
        print(loja, '|', nome)
    print('=== Conferir estados não confirmados ===')
    for row in db.execute("SELECT loja, produto, estado FROM saude_lojas WHERE estado != 'ok'"):
        print(*row)
PY
