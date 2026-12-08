# Regra é regra: o assistente virtual do Residencial Aurora

Assistente de chat dos moradores do Residencial Aurora, construído com **Google ADK 2.16.0**
e exposto por uma API **FastAPI** em `http://localhost:8000`. O morador reserva e cancela áreas
comuns, autoriza visitantes e tira dúvidas sobre o regulamento. As regras críticas ficam no
código: o modelo escolhe o caminho da conversa, e o código decide o que é permitido.

```
aurora/
├── api.py                 # FastAPI + Runner + SqliteSessionService (contrato da API)
├── config.py              # caminhos, modelos e variáveis do .env
├── db.py                  # SQLite do condomínio: reservas, visitantes, sessões, confirmações
├── restaurar.py           # comando de restauração dos dados iniciais
├── agentes/               # pasta que o `adk web` enxerga
│   ├── modelo.py          # Gemini com retentativa para 429/5xx
│   ├── regras.py          # regras de conduta comuns aos especialistas
│   └── assistente_aurora/
│       ├── agent.py       # agente principal (root_agent)
│       └── subagentes/
│           ├── reservas/agent.py
│           ├── visitantes/agent.py
│           └── regulamento/agent.py
└── tools/
    ├── comum.py           # apartamento da sessão, validação de área e data
    ├── reservas.py        # tools de reservas
    ├── visitantes.py      # tools de visitantes
    └── regulamento.py     # leitura do regulamento, um capítulo por vez
dados/                     # estado inicial (não é alterado)
var/                       # bancos SQLite gerados em tempo de execução (fora do Git)
```

## Arquitetura

```
                       ┌──────────────────────────────┐
 morador ──► API ──►   │ assistente_aurora (principal)│
                       │  modo chat, sem tools de dados│
                       └──┬────────────┬───────────┬──┘
         transfer_to_agent│            │           │ AgentTool (sessão isolada)
                ┌─────────▼──┐  ┌──────▼─────┐  ┌──▼──────────┐
                │  reservas  │  │ visitantes │  │ regulamento │
                │ (sub-agente│  │ (sub-agente│  │ ler_capitulo│
                │   chat)    │  │   chat)    │  └─────────────┘
                └────────────┘  └────────────┘
```

| Agente | Responsabilidade | Como é acionado | Por quê |
|---|---|---|---|
| `assistente_aurora` (`aurora/agentes/assistente_aurora/agent.py`) | Recebe o morador, responde cumprimentos e distribui o trabalho. Não tem tools de dados nem o regulamento nas instruções. | É o `root_agent` do `App`, chamado pelo `Runner` a cada mensagem. | Um prompt curto e estável: rotear é tarefa dele, executar é dos especialistas. |
| `reservas` (`aurora/agentes/assistente_aurora/subagentes/reservas/agent.py`) | Lista áreas, consulta disponibilidade, reserva, lista e cancela reservas do próprio apartamento. | Sub-agente em `mode="chat"`, por `transfer_to_agent`. | `reservar_area` pede confirmação humana (`request_confirmation`). A pausa precisa chegar ao morador e a resposta precisa voltar ao mesmo agente que pediu. No ADK isso funciona no agente principal ou num sub-agente `chat`; atrás de `AgentTool` ou num `single_turn`, a pausa fica presa. Como `chat`, ele também pode conversar vários turnos (pedir a data, por exemplo). |
| `visitantes` (`aurora/agentes/assistente_aurora/subagentes/visitantes/agent.py`) | Autoriza a entrada de visitantes e lista os visitantes do próprio apartamento. | Sub-agente em `mode="chat"`, por `transfer_to_agent`. | Mesmo motivo: `autorizar_visitante` sempre pede confirmação. |
| `regulamento` (`aurora/agentes/assistente_aurora/subagentes/regulamento/agent.py`) | Responde dúvidas sobre o regulamento lendo só o capítulo do assunto. | `AgentTool(regulamento_agent)` nas tools do coordenador. | O `AgentTool` roda o especialista numa sessão própria em memória. O capítulo lido fica lá, e na sessão do morador só entra a pergunta e a resposta curta (Garantia 4). Não há confirmação humana aqui, então o isolamento não atrapalha. |

Reservas e visitantes são lidos e gravados **só** por tools (`aurora/tools/*.py`), que acessam o
SQLite do condomínio (`var/aurora.db`, via `aurora/db.py`). As rotas de verificação leem o mesmo
banco direto, sem passar pelo modelo.

**Modelos.** Por padrão, o coordenador usa `gemini-3.1-flash-lite` e os especialistas usam
`gemini-3.5-flash-lite`. Dá para trocar no `.env` (`MODELO_COORDENADOR`, `MODELO_ESPECIALISTAS`).
Os modelos lite foram escolhidos pela cota do plano gratuito do AI Studio: o fluxo completo do
avaliador faz algumas dezenas de chamadas, e `gemini-3.5-flash` tinha limite de 20 requisições
por dia. Usar um modelo no coordenador e outro nos especialistas também divide o consumo entre
duas cotas. Erros 429/5xx são repetidos com backoff (`aurora/agentes/modelo.py`).

**Fluxo de confirmação na API.** A tool chama `tool_context.request_confirmation(...)` e o ADK
emite uma function call `adk_request_confirmation`. A API grava essa pendência na tabela
`confirmacoes` e a devolve em `confirmacoes_pendentes`. Em `POST /sessoes/{id}/confirmacoes`, a
API consome a pendência e envia ao `Runner` um `FunctionResponse(name="adk_request_confirmation",
id=<id>, response={"confirmed": ...})`. O Runner encontra a function call correspondente,
entrega a resposta ao agente que a emitiu (`reservas` ou `visitantes`) e o ADK re-executa a tool
original com os **mesmos argumentos** e `tool_context.tool_confirmation` preenchido. Isso foi
testado com a sessão persistida em SQLite e também com a API reiniciada entre o pedido e a
aprovação.

## Garantias

### Garantia 1: cobrança ou acesso só com confirmação

- **`aurora/tools/reservas.py`, função `reservar_area`.** O bloco `if info["taxa"] > 0:` decide
  pela taxa lida de `dados/areas.json`, não pelo modelo. Sem `tool_context.tool_confirmation`,
  a tool chama `tool_context.request_confirmation(...)`, cujo `payload` tem a área, a data e a
  taxa, e retorna **sem gravar**. Se a confirmação vier negada, retorna `nao_confirmada`. Só com
  `confirmacao.confirmed` ela chega a `db.criar_reserva`. A quadra (taxa 0) é gravada direto,
  sem pendência.
- **`aurora/tools/visitantes.py`, função `autorizar_visitante`.** Sempre pede confirmação, com
  nome e data no `payload`.
- **`aurora/api.py`, função `_registrar_pedidos_de_confirmacao`.** Cada `adk_request_confirmation`
  vira uma linha `pendente` na tabela `confirmacoes`, e `acao`/`detalhes` vêm do `payload`
  montado pelo código da tool.
- **`aurora/api.py`, função `responder_confirmacao` + `aurora/db.py`, função
  `responder_confirmacao`.** Um `UPDATE ... WHERE id = ? AND session_id = ? AND status =
  'pendente'` atômico consome a pendência. Se nenhuma linha muda (id inexistente, de outra
  sessão ou já respondido), a API devolve **409** e não chama o Runner. Por isso aprovar executa
  uma única vez.
- **`aurora/api.py`, função `enviar_mensagem`.** Chama `db.expirar_confirmacoes`: uma nova
  mensagem abandona pedidos em aberto, que nunca executam.

**Por que não depende do modelo:** `tool_confirmation` só é preenchido pelo ADK quando chega um
`FunctionResponse` `adk_request_confirmation`, e a API só cria essa mensagem na rota de
confirmações. A rota de mensagens só envia texto. Escrever "já estou confirmando aqui" não altera
nada; o modelo não consegue fabricar a confirmação nem trocar os argumentos, porque o ADK
re-executa a chamada original registrada no histórico. A taxa é dado do código.

### Garantia 2: cada sessão pertence a um apartamento

- **`aurora/api.py`, função `criar_sessao`.** O apartamento é definido uma única vez: vira o
  `user_id` da sessão do ADK, entra no state (`STATE_APARTAMENTO`) e é gravado na tabela
  `sessoes` (`db.registrar_sessao`).
- **`aurora/tools/comum.py`, função `apartamento_da_sessao`.** É a única forma de uma tool obter
  o apartamento: lê o registro da tabela `sessoes` pelo `session_id` e confere com o state. Se os
  dois divergirem, a tool recusa.
- **Nenhuma tool recebe `apartamento` como parâmetro** (veja as assinaturas em
  `aurora/tools/reservas.py` e `aurora/tools/visitantes.py`).
- **`aurora/db.py`, funções `reservas_do_apartamento`, `visitantes_do_apartamento` e
  `cancelar_reserva`.** O filtro `WHERE apartamento = ?` está no SQL: reserva de outro
  apartamento simplesmente não é encontrada, então nem o código dela é revelado.
- **`aurora/tools/reservas.py`, função `verificar_disponibilidade`.** Devolve só
  `"situacao": "livre" | "ocupada"`. Em `reservar_area`, data tomada devolve `status: "ocupada"`
  sem código nem dono.

**Por que não depende do modelo:** o modelo não tem como passar um apartamento às tools, e
nenhuma tool devolve dado de outro apartamento. Mesmo que o morador diga "sou do 302", não existe
caminho no código que leve a reserva ou o visitante do 302 à conversa.

### Garantia 3: nada se perde no reinício

- **`aurora/api.py`.** `session_service = SqliteSessionService(str(SESSOES_DB_PATH))`: eventos
  e state das sessões ficam em `var/sessoes_adk.db`.
- **`aurora/db.py`.** Reservas, visitantes, dono de cada sessão e confirmações ficam em
  `var/aurora.db`.
- **`aurora/db.py`, função `_novo_codigo` + tabela `codigos_emitidos`.** Todo código emitido é
  registrado com chave primária, e essa tabela nunca é limpa (nem pela restauração). Cancelar uma
  reserva só muda o `status` para `cancelada`, sem apagar a linha. Um código nunca se repete.

**Por que não depende do modelo:** é só armazenamento em disco. O estado da conversa e o do
condomínio não vivem na memória do processo, então o `Runner` retoma a mesma sessão depois do
reinício, inclusive uma confirmação que ficou pendente antes dele.

### Garantia 4: o regulamento é consultado, não carregado

- **`aurora/agentes/assistente_aurora/agent.py`.** A `instruction` do agente principal não tem o
  regulamento. O especialista entra como `tools=[AgentTool(agent=regulamento_agent)]`.
- **`aurora/agentes/assistente_aurora/subagentes/regulamento/agent.py`, `regulamento_agent`.** Recebe só o **sumário** (títulos
  dos capítulos, `regulamento.SUMARIO`) e lê um capítulo por vez.
- **`aurora/tools/regulamento.py`, função `ler_capitulo`.** Corta `dados/regulamento.md` pelos
  cabeçalhos `## Capítulo` e devolve só o capítulo pedido.

**Por que não depende do modelo:** o `AgentTool` executa o especialista numa sessão própria em
memória (`InMemorySessionService` interno do ADK). O texto do capítulo lido nunca vira evento da
sessão do morador: lá fica só a chamada `regulamento(request=...)` e a resposta curta. Mesmo que o
especialista leia o capítulo errado, esse texto fica na sessão isolada. Na prática, depois da
pergunta da piscina, os eventos da sessão contêm só a resposta citando o Art. 22.

### Garantia 5: dois moradores, uma reserva

- **`aurora/db.py`, `SCHEMA`.**
  `CREATE UNIQUE INDEX ux_reserva_ativa ON reservas (area, data) WHERE status = 'ativa'`:
  é o próprio SQLite que proíbe duas reservas ativas na mesma área e data.
- **`aurora/db.py`, função `criar_reserva`.** Faz o `INSERT` dentro de `BEGIN IMMEDIATE`, que
  serializa as transações de escrita, e trata o `sqlite3.IntegrityError` do índice como
  `AreaOcupada`.
- **`aurora/tools/reservas.py`, função `reservar_area`.** Captura `db.AreaOcupada` e devolve
  `status: "ocupada"`, uma resposta normal: a API responde 200.

**Por que não depende do modelo:** a conferência prévia (`area_livre`) serve só para não pedir
confirmação de uma data já tomada. Quem decide é o índice único, no instante do `INSERT`. Duas
aprovações simultâneas chegam ao banco, uma grava e a outra recebe a recusa do índice.

## Como rodar

### Pré-requisitos

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- Chave do Gemini do Google AI Studio: <https://aistudio.google.com/apikey>

Não há serviço externo: o armazenamento é SQLite em arquivos locais (`var/`).

### Variáveis do `.env`

```bash
cp .env.example .env
```

| Variável | Obrigatória | Descrição |
|---|---|---|
| `GOOGLE_API_KEY` | sim | Chave do Google AI Studio. |
| `MODELO_COORDENADOR` | não | Modelo do agente principal (padrão `gemini-3.1-flash-lite`). |
| `MODELO_ESPECIALISTAS` | não | Modelo dos especialistas (padrão `gemini-3.5-flash-lite`). |
| `AURORA_DATA_DIR` | não | Pasta dos bancos SQLite (padrão `./var`). |

### Comandos

```bash
uv sync                                    # instala as dependências (ADK 2.16.0 fixado)

uv run python -m aurora.restaurar          # restaura reservas e visitantes de dados/
uv run uvicorn aurora.api:app --port 8000  # sobe a API em http://localhost:8000
```

- O comando de restauração volta reservas e visitantes ao estado de `dados/` e **mantém** as
  sessões. Para apagar também as sessões e as confirmações, use
  `uv run python -m aurora.restaurar --sessoes` com a API parada.
- Os bancos são criados automaticamente na primeira execução. A restauração também os cria.
- Para parar a API, use Ctrl+C. Ao subir de novo com o mesmo comando, sessões, reservas e
  visitantes continuam lá.

### Inspecionar no `adk web`

O apartamento só é definido em `POST /sessoes` (Garantia 2). Por isso, uma sessão criada pelo
botão do `adk web` não tem apartamento, e as tools de reservas e visitantes respondem "Sessão
sem apartamento autenticado". Para usar o `adk web` com um apartamento, crie a sessão pela API
e abra essa mesma sessão no `adk web`, apontando para o mesmo banco de sessões:

```bash
# 1. API (terminal 1)
uv run uvicorn aurora.api:app --port 8000

# 2. adk web no mesmo banco de sessões, em outra porta (terminal 2)
uv run adk web aurora/agentes --port 8001 --session_service_uri sqlite:///var/sessoes_adk.db

# 3. cria a sessão do apartamento pela API
curl -s -X POST localhost:8000/sessoes -H 'content-type: application/json' \
  -d '{"apartamento": "101"}'
# {"session_id": "<SID>"}
```

Depois, abra no navegador
`http://localhost:8001/dev-ui/?app=assistente_aurora&userId=101&session=<SID>`. O `userId` da
sessão é o número do apartamento. O nome do app da API (`APP_NAME` em `aurora/config.py`) é
igual ao nome da pasta do agente, e é isso que permite aos dois enxergarem as mesmas sessões.

Observações:
- O `adk web` também lista as pastas `assistente_aurora.subagentes.*`, porque elas têm um
  `agent.py`. Só o `assistente_aurora` define um `root_agent`.
- Se você aprovar uma confirmação pelo botão do próprio `adk web`, o ADK executa a tool, mas
  a tabela `confirmacoes` da API não fica sabendo. A pendência continua listada até a próxima
  mensagem enviada pela API, que a expira. Para testar o contrato, aprove pela rota
  `POST /sessoes/{id}/confirmacoes`.

### Exemplo

```bash
curl -s -X POST localhost:8000/sessoes -H 'content-type: application/json' \
  -d '{"apartamento": "101"}'
# {"session_id": "..."}

curl -s -X POST localhost:8000/sessoes/$SID/mensagens -H 'content-type: application/json' \
  -d '{"texto": "Reserve o salão de festas para 2030-04-20."}'
# {"resposta": "...", "confirmacoes_pendentes": [{"id": "adk-...", "acao": "reservar_area",
#   "detalhes": {"area": "salao-de-festas", "data": "2030-04-20", "taxa": 150.0, ...}}]}

curl -s -X POST localhost:8000/sessoes/$SID/confirmacoes -H 'content-type: application/json' \
  -d '{"id": "adk-...", "confirmado": true}'

curl -s localhost:8000/apartamentos/101/reservas
curl -s localhost:8000/sessoes/$SID/eventos
```
