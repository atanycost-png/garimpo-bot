#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$HOME/apps/garimpo-teste"
main=78c659c773a41228d3905a603781a3c2d0fc901a
nome=garimpo-hml-p389
imagem=garimpo-teste:hml-78c659c
cfg=$PWD/config-garimpo-revisado.yaml
test -s "$cfg" || { echo 'YAML revisado ausente'; exit 1; }
git merge-base --is-ancestor "$main" origin/main
git diff --exit-code "$main" "$1" -- Dockerfile requirements.txt garimpo
if docker container inspect "$nome" >/dev/null 2>&1; then
  echo "Já existe um ensaio. Consulte: docker logs --tail 20 $nome"; exit 1
fi
git archive "$main" Dockerfile requirements.txt garimpo | docker build -t "$imagem" -
pasta=$(mktemp -d "$HOME/garimpo-hml389.XXXXXXXX")
git show "$1:scripts/hml389.py" > "$pasta/hml389.py"
echo "Dados exclusivos do ensaio: $pasta"
docker run -d --name "$nome" --restart=no --read-only --tmpfs /tmp \
  --cap-drop=ALL --security-opt=no-new-privileges --stop-timeout 360 \
  --user "$(id -u):$(id -g)" -e PYTHONPATH=/app -e CONFIG=/revisado.yaml \
  -e TELEGRAM_TOKEN= -e TELEGRAM_CHAT_ID= -e TELEGRAM_RADAR_CHAT_ID= \
  -v "$cfg:/revisado.yaml:ro" -v "$pasta:/ensaio" "$imagem" python -u /ensaio/hml389.py
sleep 5
docker logs --tail 12 "$nome" 2>&1
test "$(docker inspect -f '{{.State.Running}}' "$nome")" = true
docker logs "$nome" 2>&1 | grep '^INICIADO ' >/dev/null
echo 'Ensaio iniciado. Pode fechar o terminal.'
