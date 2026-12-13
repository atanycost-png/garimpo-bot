# ⛏️ Garimpo

Monitor de preços pessoal para peças de PC. Roda em Docker em qualquer servidor Linux (um mini PC, um Raspberry Pi, uma VPS), guarda o histórico em SQLite e avisa no **Telegram** quando um produto chega a um bom preço.

- 🔎 Busca os produtos por termo ou por código. Filtros por regex descartam o que não interessa (outros modelos, kits, acessórios), e itens esgotados ficam de fora.
- 💳 Guarda o preço **à vista (PIX)** e o **parcelado sem juros**, e considera as ofertas relâmpago.
- 🎯 Calcula **alvo** e **teto** sozinho a partir do histórico: p25 e mediana dos menores preços de cada dia.
- 🔔 Alerta sem spam: o mesmo item só gera um novo alerta se o preço cair mais 1%.
- 🛑 Se a loja bloquear (403/429), pausa automaticamente: 5, 10, 20... até 60 minutos.
- 📊 Manda um resumo diário no Telegram.

## Fontes

| Fonte | O que cobre | Observação |
|---|---|---|
| `kabum` | Qualquer produto da KaBuM (busca ou código) | Inclui vendedores parceiros do marketplace |
| `pichau` | Qualquer produto da Pichau (busca) | A Pichau costuma bloquear servidores (erro 403). Teste com `testar` antes de usar |
| `gpubipolar` | **Placas de vídeo** de ~19 lojas | Lê a [planilha pública do GPU Bipolar](https://gpubipolar.com/planilha). Considere [apoiar o projeto](https://apoia.se/gpubipolar) |

## Instalação

Pré-requisitos: Linux com Docker e Docker Compose, e um bot do Telegram (veja abaixo).

```bash
git clone https://github.com/atanycost-png/garimpo-bot.git
cd garimpo-bot
cp .env.example .env            # coloque TELEGRAM_TOKEN e TELEGRAM_CHAT_ID
cp config.example.yaml config.yaml   # coloque os produtos que você quer monitorar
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

O `config.yaml` e o `.env` são só seus: o git ignora os dois, então o `git pull` nunca mexe neles. Quando uma atualização trouxer opções novas, elas aparecem no `config.example.yaml`.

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
docker compose run --rm garimpo python -m garimpo testar pichau "termo"  # o que a loja devolve, sem filtros
```

O `testar` é útil para montar os filtros (`incluir`/`excluir`) de um produto novo e para ver se uma loja está bloqueando o seu servidor.

## Alvo e teto automáticos

Enquanto não houver histórico suficiente, o Garimpo usa os valores manuais de cada produto no `config.yaml`. Depois de `auto_min_dias` dias (o padrão é 14), ele passa a usar o histórico dos últimos `auto_dias` dias:

- **alvo** = p25 dos menores preços de cada dia. É o preço dos 25% dias mais baratos.
- **teto** = mediana dos menores preços de cada dia. É o preço "normal" de quem compra bem.

O cálculo usa o **menor preço de cada dia**, e não todas as ofertas, para que as lojas que cobram caro não puxem a média para cima. Para desligar em um produto, coloque `auto: false` nele.

## Adicionando produtos

No `config.yaml`:

```yaml
produtos:
  minha-peca:
    nome: Nome que aparece nos alertas
    buscas:
      kabum: ["termo de busca"]
      pichau: ["termo de busca"]
    codigos:
      kabum: [123456]                # código em kabum.com.br/produto/123456
    incluir: ['^ssd', 'nvme']        # o nome precisa casar com TODAS
    excluir: ['kit', 'notebook']     # se casar com QUALQUER uma, descarta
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
