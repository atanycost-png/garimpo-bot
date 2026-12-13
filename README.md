# ⛏️ Garimpo

[![testes](https://github.com/atanycost-png/garimpo-bot/actions/workflows/testes.yml/badge.svg)](https://github.com/atanycost-png/garimpo-bot/actions/workflows/testes.yml)

Monitor de preços pessoal para peças de PC. Roda em Docker em qualquer servidor Linux (um mini PC, um Raspberry Pi, uma VPS), guarda o histórico em SQLite e avisa no **Telegram** quando um produto chega a um bom preço.

- 🔎 Busca os produtos por termo ou por código. Filtros por regex descartam o que não interessa (outros modelos, kits, acessórios), e itens esgotados ficam de fora.
- 💳 Guarda o preço **à vista (PIX)** e o **parcelado sem juros**, e considera as ofertas relâmpago.
- 🎯 Calcula **alvo** e **teto** sozinho a partir do histórico: p25 e mediana dos menores preços de cada dia.
- 🔔 Alerta sem spam: o mesmo item só gera um novo alerta se o preço cair mais 1%, se voltar ao estoque ou se cair de novo depois de ter subido acima do teto.
- 🛑 Se a loja bloquear (403/429), pausa automaticamente: 5, 10, 20... até 60 minutos.
- 📊 Manda um resumo diário no Telegram.

**Lojas:**

| Loja | Como |
|---|---|
| KaBuM | página de busca e de produto |
| WAZ | API pública da plataforma VTEX |
| Patoloco | página de busca |
| Alligator Shop | página de busca (plataforma Dooca) |
| Enifler | página de busca (plataforma Dooca). Só informa o preço no **PIX**: use `alvo_avista`/`teto_avista` |
| ITX Gamer | página de busca |
| Inpower | página de busca (plataforma Linx Commerce) |
| Microgem | página de busca (plataforma Fbits/Wake) |
| Guerra Digital | página de busca (plataforma Nuvemshop) |
| FGTEC | página de busca (Magento 2) |
| Qualquer loja VTEX | `vtex:dominio.com.br` no config, sem código novo |
| Pichau | página de busca. ⚠️ Costuma bloquear servidores (erro 403): teste com `testar` antes |
| Powertec Gaming (`powertec`) | busca Magento, desconto PIX calculado pelos dados do produto |
| Amazon Brasil (`amazon`) | busca por termo, identifica o produto pelo ASIN |

Para ativar, descomente as chaves em `buscas` no `config.example.yaml` antes de copiar para `config.yaml`. Teste primeiro com `python -m garimpo testar powertec "ssd nvme"`. As buscas podem retornar 403 ou pedir verificação de conta, especialmente em servidores. Não é necessário fornecer credenciais.

Sem preço parcelado confirmado, o bot compara o preço anunciado apenas com `alvo_avista` e `teto_avista`. Confira a forma de pagamento na loja. Nos marketplaces, `vendedores: oficial` exclui anúncios sem confirmação de venda pela própria plataforma. O filtro de vendedores bloqueados só consegue identificar nomes exibidos na busca.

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
docker compose run --rm garimpo python -m garimpo saude     # saúde das coletas
docker compose run --rm garimpo python -m garimpo stats 30  # estatísticas e limites em uso
docker compose run --rm garimpo python -m garimpo resumo    # manda o resumo agora
docker compose run --rm garimpo python -m garimpo testar kabum "termo"  # o que a loja devolve, sem filtros
```

O `testar` é útil para montar os filtros (`incluir`/`excluir`) de um produto novo e para ver se uma loja está bloqueando o seu servidor.

## Alvo e teto automáticos

O mínimo de dias é independente para cada modalidade. Preços apenas à vista não contam como amostras de cartão. Por exemplo, com 14 dias à vista e um dia de cartão, só os limites à vista passam a automáticos se o mínimo for 14.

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
      waz: ["termo de busca"]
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

Se a loja usa a plataforma VTEX, não precisa de código: use `vtex:dominio.com.br` no config. Para saber se é VTEX, abra `https://dominio/api/catalog_system/pub/products/search?ft=teste` no navegador: se aparecer uma lista em JSON, é VTEX.

Para outras plataformas, crie `garimpo/stores/<loja>.py` com estas funções:

- `fetch(session, termo, max_pages)`, que retorna uma `list[Offer]`.
- Opcional: `fetch_product(session, codigo)`.

Depois registre a loja em `garimpo/stores/__init__.py` e escreva os testes em `tests/`.

## Testes

```bash
python -m unittest discover -s tests -v
```

## Uso responsável

Este projeto é para uso pessoal. O intervalo mínimo entre rodadas é de 1 minuto (trava no código), e o padrão é 3 minutos. Quando uma loja bloqueia, o Garimpo recua sozinho.

## Licença

[MIT](LICENSE): pode usar, modificar e distribuir, mantendo o aviso de copyright.

## Saúde das lojas

`python -m garimpo saude` consulta o SQLite sem fazer buscas nem enviar mensagens. `once` e `run` atualizam uma linha por loja e produto; `testar` não altera o painel. O comando mostra a última tentativa e o último sucesso completo (hora local), o motivo da última falha quando aplicável, o total de coletas com falha e a sequência atual. Os dados persistem entre reinícios, inclusive para produtos que já saíram da configuração.

- `ok`: todas as consultas responderam e houve resultados antes dos filtros.
- `vazio`: todas responderam, sem resultados. Também conta como sucesso.
- `parcial`: pelo menos uma respondeu e outra falhou. Ofertas válidas continuam sendo avaliadas, sem rearmar alertas de itens ausentes.
- `bloqueado` ou `erro`: nenhuma consulta respondeu com sucesso. Uma rodada inteiramente pulada durante a pausa não conta como tentativa.

A tabela é criada automaticamente sem apagar o histórico. Os contadores são por coleta do produto na loja, não por requisição HTTP. A pausa e os avisos do Telegram continuam sendo controlados por loja no processo em execução.
