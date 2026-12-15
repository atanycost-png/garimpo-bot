# ⛏️ Garimpo

[![testes](https://github.com/atanycost-png/garimpo-bot/actions/workflows/testes.yml/badge.svg)](https://github.com/atanycost-png/garimpo-bot/actions/workflows/testes.yml)

Monitor de preços pessoal para peças de PC. Roda em Docker em qualquer servidor Linux (um mini PC, um Raspberry Pi, uma VPS), guarda o histórico em SQLite e avisa no **Telegram** quando um produto chega a um bom preço.

- 🔎 Busca os produtos por termo ou por código. Filtros por regex descartam o que não interessa (outros modelos, kits, acessórios), e itens esgotados ficam de fora.
- 💳 Guarda o preço **à vista (PIX)** e o **parcelado sem juros**, e considera as ofertas relâmpago.
- 🎯 Calcula **alvo** e **teto** sozinho a partir do histórico: p25 e mediana dos menores preços de cada dia.
- 🔔 Alerta sem spam: o mesmo item pode voltar a alertar ao atingir outra modalidade ou faixa, cair pelo menos 1% na mesma referência, voltar ao estoque ou retornar de fora dos limites.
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

## P3.6 — fontes opcionais em teste

- `hardstore` em `buscas`: apenas produtos com indicação de estoque e preço à vista. Encomendas e esgotados ficam fora. O valor de uma parcela não confirma o total do cartão.
- `scripts/teste-p364.py` testa Hardstore, MA Infostore, CiaPC, detalhe seletivo Amazon, Boletando e Hardware Barato para CPU com uma cópia temporária do YAML indicado por `CONFIG` (requer termos Amazon e radar por produto). Usa SQLite descartável, entrega simulada e mostra a duração da coleta direta.

- `ciapc` (CiaPC) e `mainfostore` (MA Infostore) em `buscas`: informe os termos como nas outras lojas. O preço anunciado entra apenas na referência à vista. Parcelas com juros não são usadas. Confirme pagamento e frete na loja.
- `python -m garimpo descobrir boletando monitor`: consulta a primeira página pública do Boletando. O link abre a publicação, não a página de compra. O nome da loja é o informado pelo agregador, não uma verificação do vendedor.
- Para acompanhar a nova fonte, acrescente `boletando` à lista `fontes` do radar do produto. Não entra automaticamente em `todas`. Publicações de até 96 horas, com cupom quando disponível. Só a marca explícita de expiração encerra um registro; ausência na busca não prova esgotamento.
- `scripts/teste-p36.py` usa o YAML indicado por `CONFIG` com termos em `buscas.amazon` por produto para comparação. Não grava observações nem envia mensagens. `ssd`, `monitor` e `smartphone` são controles, não produtos novos no cadastro.

### Comparadores opcionais do radar

Acrescente `setupbarato` e/ou `promotech` às `fontes` do radar de cada produto. Não fazem parte de `todas`. Para consultar sem salvar: `python -m garimpo descobrir setupbarato 5700x3d` ou `python -m garimpo descobrir promotech "rtx 5060 ti" --gpu "RTX 5060 Ti" --vram 16`.

- SetupBarato: primeira página, loja identificada, valor anunciado atual, disponibilidade explícita e coleta há no máximo 24 horas (horário de Brasília). Não usa mínimos históricos nem parcelamento. O horário de coleta não vira data de publicação.
- Promotech: primeira página, no máximo um detalhe por consulta (menor preço encontrado após termo e filtro de GPU/VRAM). Exige título, URL canônica, BRL, disponibilidade e preço coincidentes com o modelo e a loja à vista. Data de atualização não confirmada. Os filtros restantes do radar ainda podem rejeitar o modelo; não há busca do segundo colocado.
- Os links levam ao comparador. Os resultados não confirmam estoque ou vendedor na loja, não entram nas estatísticas diretas e podem repetir o mesmo produto entre fontes. Falhas HTTP 403/429/503 suspendem apenas o comparador afetado por 30 minutos no processo do radar. Uma busca sem estrutura reconhecida é inconclusiva.
- `scripts/teste-p387.py` usa um YAML temporário com apenas essas duas fontes no radar, SQLite descartável e Telegram simulado. Verifique a saúde individual das consultas além da integridade do banco.

### Consultas simultâneas entre lojas

A coleta direta aceita `lojas_simultaneas: 1` (padrão sequencial), `2` ou `3` em `geral`. Só as consultas de lojas distintas do mesmo produto podem se sobrepor. Os produtos continuam em sequência, com pausas por loja, SQLite e alertas na thread principal. Para voltar ao modo sequencial, remova a opção. O perfil P3.7.1 é exclusivo do modo sequencial.

### Amazon: consulta seletiva opcional

Na página individual, “Estimativa de envio de X a Y dias” não significa pronta entrega. Para aceitar esse prazo, o coletor exige um preço principal, vendedor identificado, ASIN correspondente e opção de compra habilitada no formulário da oferta. Apenas lê o HTML, sem acionar o carrinho. O alerta identifica o prazo de **envio**, não de entrega, e informa tributos de importação incluídos somente quando explícitos. O parcelamento continua exigindo um plano sem juros e total confirmado. As buscas sem detalhe não reutilizam prazos antigos.

Para ativar os detalhes da Amazon, adicione `amazon_detalhes: true` ao bloco `geral` existente. O intervalo das buscas por termo não muda. Após uma busca completa, a oferta Amazon de menor preço que já passou nos filtros recebe uma consulta individual, no máximo uma vez por produto a cada 15 minutos. A tentativa é registrada no SQLite antes da requisição. O próximo detalhe ocorre na primeira rodada elegível após o intervalo, não em um relógio independente.

- Produtos com códigos ou URLs fixas da Amazon mantêm as consultas explícitas, sem consulta seletiva adicional. A opção não descobre vendedor em resultados previamente rejeitados por `vendedores: oficial`.
- Se a página não confirmar preço ou estoque, permanece o resultado da busca, sem inferir cartão ou vendedor. Esgotamento explícito ou reprovação nos filtros retira a oferta daquela rodada. O painel de saúde da busca não confirma o sucesso da página individual; confira o log de detalhe.
- O monitor não reaproveita valores antigos nas buscas intermediárias. A falta de preço parcelado não rearma por si só um alerta do cartão. A oferta mais barata na busca não é necessariamente a mais barata parcelada.

## Saúde das lojas

No painel consolidado `python -m garimpo saude`, `Inativa` identifica uma consulta fora da configuração atual. Seu histórico permanece no banco e não aumenta o total de falhas recorrentes. A identificação direta é por loja e produto, não por termo.

- Na busca da Amazon e da Powertec, se uma página posterior falhar, o monitor aproveita as ofertas válidas anteriores, indica a página no diagnóstico e registra `parcial`. A ausência de um item não rearma seu alerta durante essa coleta.
- A Amazon também recebe pausa progressiva após três falhas consecutivas de paginação ou catálogo na loja. Bloqueios explícitos continuam com pausa imediata.
- No radar automático, HTTP 403/429/503 no Promobit pausa apenas a loja afetada por 30 minutos, depois 60 em caso de novo bloqueio. A pausa é em memória e não conta como tentativa. Após uma leitura bem-sucedida o intervalo volta ao normal.
- No Hardware Barato, a mensagem explícita de ausência de ofertas conta como vazio. Preços da tabela histórica não são anúncios ativos.

`python -m garimpo saude` consulta o SQLite sem fazer buscas nem enviar mensagens. `once` e `run` atualizam uma linha por loja e produto; `testar` não altera o painel. O comando mostra a última tentativa e o último sucesso completo (hora local), o motivo da última falha quando aplicável, o total de coletas com falha e a sequência atual. Os dados persistem entre reinícios, inclusive para produtos que já saíram da configuração.

- `ok`: todas as consultas responderam e houve resultados antes dos filtros.
- `vazio`: todas responderam, sem resultados. Também conta como sucesso.
- `parcial`: pelo menos uma respondeu e outra falhou. Ofertas válidas continuam sendo avaliadas, sem rearmar alertas de itens ausentes.
- `bloqueado` ou `erro`: nenhuma consulta respondeu com sucesso. Uma rodada inteiramente pulada durante a pausa não conta como tentativa.

A tabela é criada automaticamente sem apagar o histórico. Os contadores são por coleta do produto na loja, não por requisição HTTP. A pausa e os avisos do Telegram continuam sendo controlados por loja no processo em execução.

## GPU, VRAM e acompanhamento por URL

Campos **opcionais** em cada produto. As configurações anteriores continuam válidas. `gpu` compara a família, o número e o sufixo (RTX, GTX ou RX); `vram_gb` exige `gpu` e uma capacidade explícita. Uma busca com `gpu: RTX 5060 Ti` e `vram_gb: 16` aceita `RTX5060TI 16GB` e rejeita `RTX 5060 Ti 8GB + 16GB RAM`. O filtro é conservador e baseado no título: se houver modelos conflitantes, capacidades ambíguas ou indícios de kit/PC, pode descartar um anúncio válido. As regras `incluir`, `excluir` e de vendedor continuam valendo. Use `incluir: []` quando não precisar de expressões extras.

`urls` aceita links HTTPS de produto KaBuM (`/produto/ID/...`), Powertec Gaming (slug de produto na raiz), Amazon Brasil (`/dp/ASIN` ou `/nome/dp/ASIN`) e WAZ (`/slug/p`). Na busca por termo da Amazon, o preço anunciado não confirma cartão nem vendedor. Em URLs individuais, o coletor exige ASIN e estoque confirmados, lê o vendedor no bloco de venda (não no de envio) e só registra cartão se o resumo principal informar o total parcelado sem juros. Uma estimativa de envio sozinha não confirma estoque. A WAZ deve devolver exatamente o produto solicitado. Não é um coletor de URLs arbitrárias. Parâmetros de rastreamento e fragmentos são descartados e códigos repetidos são consultados uma vez. Não misture produtos diferentes na mesma chave: o histórico é por chave. Exemplos:

```yaml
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
```

O log da rodada e o resumo diário mostram o menor preço à vista e o menor parcelado separadamente, com os respectivos vendedores. O resumo não exibe a modalidade sem dados. Na Amazon, `saude` distingue uma página de verificação de uma resposta sem cards reconhecidos ou sem preços utilizáveis. O diagnóstico não garante disponibilidade da loja. `testar` continua mostrando a busca bruta, sem filtro de GPU.

### Teste isolado em uma cópia de desenvolvimento

Requer a configuração básica do Compose (`.env` e `config.yaml` existentes). O script usa um banco e uma configuração temporários dentro do contêiner, desliga o Telegram, faz consultas reais, mostra `saude`, `stats` e lista os títulos aceitos. Verifique os estados e os modelos; código de saída zero não significa que todas as lojas responderam.

```sh
docker compose -p garimpo-teste run --build --rm -T garimpo sh -s < scripts/teste-p2.sh 2>&1 | tee teste-p2.txt
```

## P3 experimental: descoberta manual

```sh
python -m garimpo descobrir todas "rtx 5060 ti" --gpu "RTX 5060 Ti" --vram 16
python -m garimpo descobrir magalu "rtx 5060 ti"
python -m garimpo descobrir terabyte "memoria"
python -m garimpo descobrir pichau "radeon"
python -m garimpo descobrir mercadolivre "smart tv"
```

- **Magalu via Zoom:** primeira página de busca. Apenas anúncios atribuídos à Magazine Luiza, sem marcação de marketplace. A data de atualização não está confirmada.
- **Terabyte, Pichau e Mercado Livre via Promobit:** primeira página de promoções de cada loja, não o catálogo. O termo é filtrado localmente, ignorando acentos, espaços e pontuação. Só entram publicações com até 96 horas, data válida, domínio correspondente, preço positivo do tipo NORMAL e status APPROVED, RECENTS ou TOP_OFFER. A data é de publicação, não de verificação do preço. Cupons são exibidos sem aplicar descontos extras.

`todas` consulta o Zoom e o Promobit para a Magalu e o Promobit para as outras três lojas. Para manter a compatibilidade, `magalu` sozinho consulta apenas o Zoom. Se alguma consulta falhar, o comando indica resultado parcial e mantém os resultados das outras. Se todas falharem, sai com erro.

`--gpu` aplica o filtro de modelo ao título e exclui anúncios identificados como usados, recondicionados, vitrine ou open box. `--vram` requer `--gpu` e capacidade explícita em GB. O termo de busca continua obrigatório. Sem essas opções, a consulta não exige GPU ou capacidade.

**Repetições:** a mesma publicação aparece uma vez por fonte, loja e ID. Para comparar fontes, anúncios da mesma loja com chip, memória e código de fabricante reconhecido coincidentes aparecem juntos. A identificação de códigos é conservadora (alguns padrões ASUS, Zotac, MSI e Gigabyte). Não presume vendedor idêntico: mantém os links, preços e cupons distintos. Sem código confiável, títulos parecidos ficam separados. Os grupos só valem para a execução atual.

O comando não carrega `config.yaml`, não abre o banco e não envia Telegram. Confirme preço, vendedor, estoque e condições de pagamento na loja. Busca vazia não significa esgotamento. Esses agregadores não são fontes de monitoramento automático em `buscas`.

## Radar local de promoções (experimental, sem Telegram)

```sh
python -m garimpo radar todas "rtx 5060 ti" --gpu "RTX 5060 Ti" --vram 16
python -m garimpo radar listar
python -m garimpo radar historico
```

`radar` usa as mesmas consultas e filtros de `descobrir`, mas grava `radar_ofertas` e `radar_eventos` no SQLite indicado por `DB_PATH` (padrão `data/garimpo.db`). Não altera as observações, os alertas ou as estatísticas do monitor. A consulta manual não envia mensagens. `once` roda apenas o monitor direto. `descobrir` continua sem gravação. `listar` e `historico` mostram até 50 registros locais sem consultar lojas. A limpeza é feita pelo radar automático quando ativo.

O identificador é fonte + loja + ID de publicação, independente do termo usado. O agrupamento por modelo é apenas visual. A primeira leitura é `nova`; uma `repetida` só atualiza os dados e o contador. Alterações de preço anunciado em centavos (`queda`/`alta`) e mudanças de `cupom` geram um evento, combinados se simultâneos. Não há desconto calculado nem confirmação de preço na loja. Só o radar automático pode preencher `notificado_em`.

O radar só marca `encerrada` quando o Promobit sinaliza `FINISHED` para um ID conhecido na página consultada. Se o ID voltar entre as ofertas elegíveis, gera `reaberta`. A ausência na página ou uma falha de rede não significa encerramento. `listar` mostra `desatualizada` após 24 horas sem observação e `fora da janela` após 96 horas da publicação no Promobit. São avisos de idade, não eventos de estoque.

### Validar em contêiner descartável

```sh
docker compose -p garimpo-teste run --build --rm -T garimpo sh -s < scripts/teste-p3.sh 2>&1 | tee teste-p3.txt
```

O teste usa banco temporário, consulta todas as fontes e repete a busca da Magalu via Zoom. Se os anúncios não mudarem, a segunda leitura não gera novos eventos. Os resultados dependem da disponibilidade das fontes.

## Radar automático no mesmo bot (opcional)

Copie a seção `radar` de `config.example.yaml` para a raiz do `config.yaml`. Ajuste `buscas` e teste com `python -m garimpo radar simular`, mesmo com `ativo: false`. A simulação consulta fontes reais com banco descartável e exibe prévias de ofertas novas sem chamar o Telegram. Em Docker, para testar o exemplo sem substituir seu config:

```sh
docker compose -p garimpo-teste run --build --rm -T -v "$PWD/config.example.yaml:/app/exemplo.yaml:ro" -e CONFIG=/app/exemplo.yaml garimpo python -m garimpo radar simular
```

Para ativar, use `radar.ativo: true` e reinicie `run`. O radar usa uma thread no mesmo processo, espera `intervalo_minutos` após cada rodada e compartilha `TELEGRAM_TOKEN`. Por padrão envia para `TELEGRAM_CHAT_ID`; para outro chat em que o bot possa publicar, defina `TELEGRAM_RADAR_CHAT_ID` no `.env`. Não rode duas instâncias sobre o mesmo banco.

Cada busca aceita `termo`, `loja` (padrão `todas`), `gpu` e `vram_gb` opcionais. Usa as mesmas fontes de `descobrir`. A primeira consulta bem-sucedida por fonte, loja, termo e filtros é silenciosa, inclusive se vier vazia; reiniciar não reinicia essa referência. O histórico é compartilhado com o radar manual, mas não com as estatísticas de preços diretos.

Por padrão alerta novas publicações e reaberturas, quedas de pelo menos 3% sobre a leitura anterior e cupons adicionados ou alterados. Alta isolada e remoção de cupom não alertam. Falhas de envio permitem nova tentativa se a publicação reaparecer sem mudança; um evento posterior invalida o anterior. Se o Telegram aceitar uma mensagem mas a conexão cair antes da confirmação, pode haver repetição.

## Cobertura e radar de placas de vídeo

```sh
python -m garimpo cobertura "rtx 5060 ti" mouse memória ssd --placa rtx-5060-ti-16gb
python -m garimpo descobrir hardwarebarato rtx-5060-ti-16gb --gpu "RTX 5060 Ti" --vram 16
```

`cobertura` não usa banco nem Telegram. Compara termos na primeira página do Promobit por loja (publicações elegíveis em 96 h), conta anúncios da Magalu nas buscas do Zoom e mostra links aceitos por loja para cada `--placa`. As contagens têm critérios diferentes, podem se sobrepor e não devem ser somadas. Erro de consulta não é falta de estoque. Os termos no Promobit aceitam palavras unidas, mas `mouse` não casa com `mousepad`.

O [Hardware Barato](https://www.hardwarebarato.com/produtos/placas-de-video) usa o caminho da página de modelo em vez de uma busca livre. Não é incluído por padrão em `todas`. Pode ser usado com `descobrir`, `radar` ou adicionando esta entrada em `radar.buscas`:

```yaml
- loja: hardwarebarato
  termo: rtx-5060-ti-16gb
  gpu: RTX 5060 Ti
  vram_gb: 16
```

São anúncios indiretos, sem data de atualização confirmada. Apenas links HTTPS para destinos permitidos são aceitos, inclusive a vitrine Magazine Você para Magalu. Os links podem conter referências de afiliados da fonte. Para GPUs com modelo e memória identificados, até dois links `meli.la` por página são avaliados sem redirecionamento automático. Só se aceita a vitrine `/social/hardwarebarato` do Mercado Livre com GPU e VRAM compatíveis no título e um único destino de produto no botão “Ir para produto”. Outros encurtadores são ignorados. O preço pode depender de cupom. A saúde registra a consulta à tabela, não a resolução de cada link. A identidade usa domínio e caminho; no Mercado Livre também preserva a seleção comercial (anúncio, vendedor e variação), sem parâmetros de rastreamento. A presença da loja na lista de destinos não garante anúncios disponíveis. Teste isolado: `docker compose -p garimpo-teste run --build --rm -T garimpo sh -s < scripts/teste-p32.sh`.

### Expansão do radar

Para incluir o Hardware Barato em uma busca automática `loja: todas`, adicione `hardwarebarato: true` ao lado de `gpu` e `vram_gb` (veja `config.example.yaml`). O caminho é inferido pela GPU, com memória explícita para RTX 3060, 4060 Ti, 5060 Ti e RX 9060 XT. Nem todo modelo tem uma página correspondente. Para outros caminhos, use a entrada explícita `loja: hardwarebarato` com `termo` igual ao trecho após `/produtos/`:

```sh
python -m garimpo descobrir hardwarebarato processadores/ryzen-5-5500
python -m garimpo descobrir hardwarebarato placas-mae/amd-am4-b450/asrock-b450m-hdv-r40
python -m garimpo descobrir hardwarebarato memorias-ram/ddr4-8gb-3200
python -m garimpo descobrir hardwarebarato fontes/gamemax-gp650-650w
python -m garimpo radar saude
```

`radar saude` lê o último estado persistido por fonte, destino, termo e filtros do radar automático: quantidade, falhas consecutivas, última tentativa e último sucesso. Não consulta a rede nem mede entregas do Telegram. `vazio` é uma resposta sem candidatos aceitos. A simulação não modifica esses dados.

Dentro de uma rodada, consultas idênticas rodam uma vez. Entre fontes, anúncios com mesma loja, GPU, memória, código de fabricante reconhecido, preço, cupom e mudança equivalente geram um só aviso após envio bem-sucedido. As publicações e eventos continuam separados no banco. Sem identidade forte não há supressão.

Teste com banco descartável e Telegram bloqueado: `docker compose -p garimpo-teste run --build --rm -T garimpo sh -s < scripts/teste-p322.sh`.

## P3.3 — um cadastro para o monitor e o radar

```yaml
radar:
  ativo: true
  intervalo_minutos: 15
produtos:
  gpu:
    nome: RTX 5060 Ti 16GB
    gpu: RTX 5060 Ti
    vram_gb: 16
    incluir: []
    excluir: [notebook, kit]
    buscas: {kabum: ["rtx 5060 ti"], amazon: ["rtx 5060 ti"]}
    alvo_avista: 4500
    teto_avista: 5000
    radar:
      ativo: true
      fontes: [zoom, promobit, hardwarebarato]
      herdar_limites: true
```

No `run`, habilite o radar global e o do produto. `once` permanece direto. `radar simular` usa banco temporário e simula novas publicações, mesmo com o interruptor global desligado. Usa o primeiro termo de busca direta (ou GPU/CPU/nome se não houver); `radar.termo` dentro do produto substitui essa escolha. Sem `fontes`, usa Zoom e Promobit. Hardware Barato automático aceita GPU, CPU ou RAM com frequência; use uma busca independente por caminho para outras categorias.

- Com `herdar_limites: true`, usa somente referências **manuais** `alvo_avista` e `teto_avista` (`geral.alertar_teto: false` desativa o teto herdado). Sem referência habilitada a configuração é rejeitada. Não presume PIX, parcelas nem vendedor; não importa estatísticas automáticas. Produtos com restrição de vendedor não podem ativar a herança de cadastro.
- Para limites próprios, omita `herdar_limites` e use `alvo` e/ou `teto` no radar do produto ou em `radar.buscas`. Valores em reais, inclusivos. Só alvo equivale a limitar pelo alvo. Sem limites próprios ou herança não há filtro por preço.
- `incluir` exige todas as expressões regulares; `excluir` rejeita qualquer correspondência. Filtros adicionais do radar somam-se aos do produto. Preços acima do máximo ficam no histórico do radar, sem alerta. Entrar no teto ou alvo por uma queda pode avisar mesmo abaixo da queda percentual mínima, respeitando `alertar_quedas` e a primeira rodada silenciosa.
- Remova a busca independente antiga se ela duplicar o produto. As regras são alternativas: uma regra sem teto pode permitir um aviso que outra bloquearia. Consultas iguais compartilham a coleta. A mesma publicação é registrada uma vez por rodada.

Teste isolado: `docker compose -p garimpo-teste run --build --rm -T garimpo sh -s < scripts/teste-p33.sh`.

### Filtros de CPU e RAM

Use um tipo por produto (`gpu`, `cpu` ou `ram`). Exemplo de entradas em `produtos`:

```yaml
produtos:
  ryzen-5700x3d:
    nome: Ryzen 7 5700X3D
    cpu: Ryzen 7 5700X3D
    buscas: {kabum: ["ryzen 7 5700x3d"]}
    radar: {ativo: true, fontes: [zoom, promobit, hardwarebarato]}

  ram-32:
    nome: DDR4 32 GB (2x16) desktop
    ram:
      tipo: DDR4
      capacidade_gb: 32
      frequencia: 3200
      modulos: 2
      formato: desktop
    buscas: {kabum: ["memoria ddr4 32gb 3200"]}
    radar: {ativo: true, fontes: [hardwarebarato]}
```

O monitor e o radar automático aplicam os mesmos filtros ao título, além de `incluir` e `excluir`. A busca independente em `radar.buscas` também aceita `cpu` e `ram`. A configuração não altera retroativamente as observações salvas.

- CPU: informe a família e o modelo com sufixo (Ryzen 5 5500, Intel Core i5-12400F, Core Ultra 5 225F). O filtro rejeita outros sufixos, kits e indícios de computador completo. Não reconhece anúncios que trazem só o código de fabricante.
- RAM: `tipo` (DDR3, DDR4, DDR5) e `capacidade_gb` total são obrigatórios. `frequencia` é um inteiro como 3200. `modulos` exige composição explícita como 2x16GB ou 16GB x 2. `formato: desktop` exige desktop, DIMM ou UDIMM; `notebook` exige SO-DIMM, notebook ou laptop. Omitir formato permite ambos. Não assume que 32GB é um pente único. Se um requisito não estiver indicado, a oferta é descartada.
- No Hardware Barato, o caminho automático de RAM exige frequência e o de CPU depende da existência da página. `vazio` não confirma falta de estoque. Links novos do Mercado Livre descartam rastreamento e mantêm filtros do anúncio e vendedor informados.

Teste sem Telegram nem banco de produção: `docker compose -p garimpo-teste run --build --rm -T garimpo sh -s < scripts/teste-p332.sh`.

### Resumo, agrupamento e manutenção

- `python -m garimpo resumo --simular` monta o texto localmente, sem enviar. `resumo` sem argumento continua enviando ao chat principal. O horário usa `geral.resumo_diario`. Um envio recusado não marca o resumo como entregue; a próxima rodada pode tentar de novo.
- Com radar ativo no mesmo chat, o resumo mostra primeiro o monitor direto e depois preços anunciados, não confirmados. Com chats diferentes, o radar fica fora do resumo principal por padrão. `radar.incluir_no_resumo` força a inclusão (`true`) ou exclusão (`false`). Mensagens grandes podem ser divididas pelo Telegram.
- O resumo do radar considera a última observação elegível de cada publicação vista hoje pelo automático, dentro dos limites da coleta, inclusive na primeira rodada silenciosa. Descarta encerradas e publicações fora da janela. Mostra até cinco grupos em ordem de preço e três anúncios por grupo. Não representa confirmação de estoque nem histórico de mínimas diretas.
- Alertas da mesma rodada e destaques do dia agrupam lojas diferentes quando há identificação forte: GPU + VRAM + código de peça reconhecido ou CPU + código de caixa Intel/AMD reconhecido. Cada anúncio mantém link, evento e histórico independentes. Preços ou títulos parecidos sozinhos não bastam. RAM e CPU sem código compatível ficam separadas.
- `python -m garimpo saude` combina monitor e radar. Consultas com pelo menos duas falhas seguidas vêm destacadas. `radar saude` continua exclusivo do radar. Resposta vazia não é falha.
- `radar.historico_dias` (padrão 90) controla a limpeza após a primeira rodada automática do dia e após reiniciar. Eventos antigos, ofertas inativas e diagnósticos antigos são removidos. Ofertas ainda observadas e eventos com entrega pendente válida são preservados. Pendências de ofertas encerradas ou sem observação além da retenção expiram. Uma publicação removida e depois reencontrada pode voltar como nova. O monitor direto continua usando `geral.historico_dias`.

Teste isolado com dados reais, envio simulado e banco descartável:

```sh
docker compose -p garimpo-teste run --build --rm -T garimpo sh -s < scripts/teste-p333.sh
```

### Homologação P3.4 e atualização

Na raiz do **clone de testes** (`~/apps/garimpo-teste`), use Bash no host Linux com Python 3, Docker e espaço para cópias temporárias:

```bash
set -o pipefail
sh scripts/teste-p34.sh 2>&1 | tee teste-p34.txt
```

O script espera o contêiner antigo `garimpo` com montagens `/app/data` e `/app/config.yaml` e banco `garimpo.db`. Não adivinha outros caminhos. Usa `docker inspect` apenas para localizar essas montagens e a API de backup do SQLite com origem em modo de leitura. A pasta temporária privada é descartada ao sair: **não é um backup permanente**. O `.env` não é copiado. Não rode com `sudo` para contornar falhas de identificação ou permissão.

A suíte e a validação da cópia rodam sem rede, com a imagem `garimpo-teste:p34`. Contadores de alertas podem aumentar na separação por modalidade. Só o último ensaio usa lojas reais (KaBuM e Hardware Barato), com dados descartáveis e Telegram simulado. Confira a saúde mesmo em caso de saída zero. `sh scripts/teste-p34.sh --fixture` usa dados sintéticos, sem consultar o contêiner antigo ou lojas.

- O Compose agora deixa o nome do contêiner a cargo do projeto. Prefira `docker compose logs garimpo` e `docker compose ps` no diretório correto. Não compartilhe diretório de dados nem rode dois emissores sobre o mesmo banco. Revise automações que dependam do nome fixo antes de atualizar.
- Cada modalidade que atingiu o limite tem sua referência. O monitor só confirma o envio após HTTP 200 e `ok: true`; se falhar, reavalia a oferta na próxima coleta. As chaves antigas são convertidas na primeira rodada com ofertas a partir do histórico disponível. Sem observação correspondente, a referência antiga fica arquivada e pode haver um novo aviso. O resumo agendado retoma blocos pendentes no mesmo dia e destino. Interrupção entre entrega e gravação do recibo ainda pode repetir mensagens.
- No radar, as páginas Promobit são reutilizadas por loja somente na rodada automática, incluindo falhas. Reservas são feitas por bloco antes do envio. A identidade antiga do Mercado Livre migra pelo último link conhecido quando o caminho reaparece; ofertas já sobrescritas não são reconstruídas.
- Antes de produção, valide a cópia, o envio autorizado em chat de teste e um ciclo diário isolado. Registre a imagem e a configuração anteriores, faça backup privado verificável do banco e dos arquivos locais e mantenha o projeto Compose original. Comece com radar desativado. Se houver regressão, pare a nova instância, preserve o estado recente e recupere a versão anterior com a configuração correspondente; se necessário restaure o backup validado, conciliando gravações posteriores. Nunca use `down -v` para atualizar.

### Ensaio opcional de 24 horas no NUC (Telegram real)

Use o clone de teste limpo, revisado, em Linux com Python 3.9+ e Docker local. Crie um grupo privado **Garimpo Teste** só com você e o bot existente. Não adicione outros participantes nem torne o grupo público durante o ensaio. Não use o chat de produção. Rode `python3 scripts/homologacao.py` no host e informe o ID negativo do grupo localmente. O script confere ID, título, tipo, privacidade e quantidade de membros no início. Não consulta `getUpdates` nem altera webhooks. Requer o contêiner original `garimpo` com token e ID principal numérico. O script lê esses valores via Docker, passa a credencial em arquivo temporário privado removido na inicialização e não altera a configuração original.

O contêiner descartável `garimpo-hml-24h` roda em segundo plano com banco e configuração próprios. Monitora um i5-12400F na KaBuM e no Hardware Barato em intervalos de aproximadamente 15 minutos, com aviso da primeira rodada do radar e resumo às 21h (se já passou, tenta na primeira rodada). Não modifica limites reais nem copia o banco de produção. O relatório `resultado.txt` fica na pasta indicada pelo script, junto ao banco de teste. Guarde apenas o necessário após verificar o resultado. Para interromper antecipadamente: `docker stop garimpo-hml-24h`. Não reinicia após reboot; um ensaio interrompido não equivale a 24 horas.
