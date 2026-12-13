# ⛏️ Garimpo

Monitor de preços pessoal para peças de PC. Roda em Docker em qualquer servidor Linux (um mini PC, um Raspberry Pi, uma VPS), guarda o histórico em SQLite e avisa no **Telegram** quando um produto chega a um bom preço.

- 🔎 Busca os produtos por termo ou por código, com filtros por regex. Assim, PC montado, versão de 8 GB e item esgotado não entram.
- 💳 Guarda o preço **à vista (PIX)** e o **parcelado sem juros**, e considera as ofertas relâmpago.
- 🎯 Calcula **alvo** e **teto** sozinho a partir do histórico: p25 e mediana dos menores preços de cada dia.
- 🔔 Alerta sem spam: o mesmo item só gera um novo alerta se o preço cair mais 1%.
- 🛑 Se a loja bloquear (403/429), pausa automaticamente: 5, 10, 20... até 60 minutos.
- 📊 Manda um resumo diário no Telegram.

**Lojas:** KaBuM ✅ · Pichau ✅ · próximas: Terabyte, Magalu...

## Instalação

Pré-requisitos: Linux com Docker e Docker Compose, e um bot do Telegram (veja abaixo).

```bash
git clone https://github.com/atanycost-png/garimpo-bot.git
cd garimpo-bot
cp .env.example .env            # coloque TELEGRAM_TOKEN e TELEGRAM_CHAT_ID
mkdir -p data && sudo chown 1000:1000 data
docker compose build
docker compose run --rm garimpo python -m garimpo test-telegram
docker compose run --rm garimpo python -m garimpo once
docker compose up -d
```

### Atualizar

```bash
cd garimpo-bot
git pull
docker compose up -d --build
```

O `config.yaml` faz parte do repositório. Se você mudar algo nele no seu servidor, o `git pull` pode reclamar de conflito. Para ter uma configuração só sua, sem conflito, faça assim:

```bash
cp config.yaml config.local.yaml
```

Depois, no `compose.yaml`, troque `./config.yaml` por `./config.local.yaml`. O `config.local.yaml` é ignorado pelo git.

### Bot do Telegram

1. No Telegram, fale com o **@BotFather**, mande `/newbot` e copie o token.
2. Mande qualquer mensagem para o seu bot.
3. Abra `https://api.telegram.org/bot<TOKEN>/getUpdates` no navegador e copie o `chat.id`.

## Comandos

```bash
docker compose logs -f garimpo                             # acompanhar as rodadas
docker compose run --rm garimpo python -m garimpo once      # rodada manual
docker compose run --rm garimpo python -m garimpo stats 30  # estatísticas e limites em uso
docker compose run --rm garimpo python -m garimpo resumo    # manda o resumo agora
docker compose run --rm garimpo python -m garimpo testar pichau "rtx 5060 ti"  # o que a loja devolve, sem filtros
```

O `testar` é útil para montar os filtros (`incluir`/`excluir`) de um produto novo e para ver se uma loja está bloqueando o seu servidor.

## Alvo e teto automáticos

Enquanto não houver histórico suficiente, o Garimpo usa os valores manuais do `config.yaml`. Depois de `auto_min_dias` dias (o padrão é 14), ele passa a usar o histórico dos últimos `auto_dias` dias:

- **alvo** = p25 dos menores preços de cada dia. É o preço dos 25% dias mais baratos.
- **teto** = mediana dos menores preços de cada dia. É o preço "normal" de quem compra bem.

O cálculo usa o **menor preço de cada dia**, e não todas as ofertas, para que as lojas que cobram caro não puxem a média para cima. Para desligar em um produto, coloque `auto: false` nele.

## Adicionando produtos

```yaml
produtos:
  minha-peca:
    nome: Nome bonito
    buscas:
      kabum: ["termo de busca"]
    codigos:
      kabum: [123456]                # código em kabum.com.br/produto/123456
    incluir: ['^placa de v[ií]deo']  # o nome precisa casar com TODAS
    excluir: ['pc gamer']            # se casar com QUALQUER uma, descarta
    vendedores: todos                # ou "oficial"
    vendedores_bloqueados: []
    aceitar_openbox: false           # true = inclui produtos abertos/vitrine
    alvo_parcelado: 1000
    teto_parcelado: 1200
```

## Adicionando uma loja

Crie `garimpo/stores/<loja>.py` com estas funções:

- `fetch(session, termo, max_pages)`, que retorna uma `list[Offer]`.
- Opcional: `fetch_product(session, codigo)`.

Depois registre a loja em `garimpo/stores/__init__.py` e escreva os testes em `tests/`.

## Testes

```bash
python -m unittest discover -s tests -v
```

## Uso responsável

Este projeto é para uso pessoal. O intervalo mínimo entre rodadas é de 1 minuto (trava no código), e o padrão é 3 minutos. Quando uma loja bloqueia, o Garimpo recua sozinho.
