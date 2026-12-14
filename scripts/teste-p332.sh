#!/bin/sh
set -eu
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
export DB_PATH="$work/teste.db" CONFIG="$work/config.yaml"
export TELEGRAM_TOKEN='' TELEGRAM_CHAT_ID='' TELEGRAM_RADAR_CHAT_ID=''
python - <<'PY'
import os
from pathlib import Path
from unittest.mock import patch
import yaml
from garimpo.__main__ import Garimpo, main
from garimpo.models import Product

produtos = {}
for cpu in ("Ryzen 5 5500", "Ryzen 7 5700X3D", "Core i5-12400F"):
    produtos[cpu] = dict(nome=cpu, cpu=cpu, buscas={"kabum":[cpu]})
produtos["ram"] = dict(nome="DDR4 8 GB", ram=dict(tipo="DDR4", capacidade_gb=8, frequencia=3200),
                       buscas={"kabum":["memoria ddr4 8gb 3200"]})
for p in produtos.values():
    p["radar"] = dict(ativo=True, fontes=["hardwarebarato"])
produtos["gpu"] = dict(nome="RTX 5060 Ti", gpu="RTX 5060 Ti", vram_gb=16,
                       radar=dict(ativo=True, fontes=["hardwarebarato"]))
config = dict(geral=dict(paginas=1), radar=dict(ativo=True), produtos=produtos)
Path(os.environ["CONFIG"]).write_text(yaml.safe_dump(config))
with patch("requests.Session.post", side_effect=AssertionError("envio inesperado")):
    app = Garimpo(os.environ["CONFIG"], os.environ["DB_PATH"])
    for p in app.produtos:
        if p.buscas:
            ofertas = app.coletar(p)
            print(p.nome, "| diretas:",len(ofertas))
            if p.ram:
                for formato in ("desktop", "notebook"):
                    filtro = Product("ram", "RAM", [], ram=dict(p.ram, formato=formato))
                    aceitas = [o for o in ofertas if filtro.matches(o)]
                    print(formato, "| formato explícito:", len(aceitas))
                    for o in aceitas[:3]:
                        print("  ", o.name[:145])
            else:
                for o in ofertas:
                    print("  ", o.name[:145])
    app.radar.rodada()
    app.session.close()
    app.db.conn.close()
main(["garimpo", "saude"])
main(["garimpo", "radar", "saude"])
main(["garimpo", "radar", "listar"])
PY