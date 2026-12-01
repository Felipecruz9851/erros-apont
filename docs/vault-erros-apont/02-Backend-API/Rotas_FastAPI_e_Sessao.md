---
modulo: "Rotas_FastAPI_e_Sessao"
tipo: "backend"
linguagem: "python"
data_atualizacao: 2026-10-19
tags: [codigo, backend, api, fastapi, pydantic]
---

# Módulo: Rotas_FastAPI_e_Sessao

**Responsabilidade:** Servidor FastAPI responsável por receber credenciais efêmeras em memória, gerenciar ciclo de vida da execução assíncrona, orquestrar os workers e expor dados calculados para o dashboard Líder Design.

## Rotas Implementadas (`backend/app/api/`)
* `POST /api/v1/pipeline/start` (`pipeline.py`): Recebe `StartPipelineRequest` com credenciais, período de datas e filtro de fábricas; armazena senhas temporariamente via `InMemorySecurityManager` e dispara o orquestrador em background retornando `202 Accepted` com `execution_id`.
* `GET /api/v1/pipeline/status/{execution_id}` (`pipeline.py`): Retorna o percentual de progresso, estágio atual (`ExecutionState`), contagem de tarefas concluídas e tempo decorrido.
* `GET /api/v1/results/{execution_id}` (`results.py`): Retorna `ResultsResponse` com KPIs consolidados (`SummaryMetrics`) e lista paginada de divergências com suporte a filtros por `fabrica`, `local_producao` e `status_divergencia`.
* `GET /api/v1/results/{execution_id}/export` (`results.py`): Gera download instantâneo nos formatos `csv` (separador `;` com encoding `utf-8-sig` para Excel) ou `json`.
* `GET /api/v1/contacts` (`contacts.py`): Lista todos os contatos cadastrados no JSON persistente do servidor.
* `POST /api/v1/contacts` (`contacts.py`): Cadastra novo contato vinculando nome, e-mail e locais de produção atribuídos.
* `GET /api/v1/contacts/locations` (`contacts.py`): Retorna lista única dos locais de produção fabris disponíveis para seleção.
* `PUT /api/v1/contacts/{id}` / `DELETE /api/v1/contacts/{id}`: Atualiza e remove contatos.
* `GET /api/v1/emails/summary` (`emails.py`): Retorna resumo agregado de divergências filtradas por contato e seus locais atribuídos.
* `POST /api/v1/emails/preview` (`emails.py`): Gera prévia do assunto, saudação condicional (Bom dia/Boa tarde) e tabela de divergências do contato.
* `POST /api/v1/emails/send` (`emails.py`): Executa disparo de e-mails em lote ou individual via SMTP (com cópia opcional na pasta Enviados via IMAP `APPEND`) ou simulação registrada.
* `GET /api/v1/scheduler/status` / `PUT /api/v1/scheduler/config` (`scheduler.py`): Consulta estado do agendador online, credenciais mascaradas, config IMAP e agendamentos; salva credenciais da intranet criptografadas (AES-256-GCM) e configurações IMAP.
* `POST /api/v1/scheduler/test-intranet` / `POST /api/v1/scheduler/test-imap` (`scheduler.py`): Testa autenticação na intranet e conexão IMAP com detecção automática da pasta Enviados.
* `POST /api/v1/scheduler/jobs`, `PUT /api/v1/scheduler/jobs/{id}`, `PATCH /api/v1/scheduler/jobs/{id}/toggle`, `DELETE /api/v1/scheduler/jobs/{id}`, `POST /api/v1/scheduler/jobs/{id}/run-now`, `GET /api/v1/scheduler/history` (`scheduler.py`): CRUD de agendamentos, disparo imediato e histórico de execuções.
* `GET /` e `GET /{full_path:path}` (`backend/main.py`): Serve a interface Single Page Application (SPA) React compilada (`frontend/dist`), montando `/assets` e redirecionando rotas internas de navegação para `index.html`.


## Dependências (Grafo)
**⬅️ Quem chama este módulo (Entrada):**
* [[Interface_Login_e_Resultados]]
* [[usePipeline]]

**➡️ Quem este módulo chama (Saída/Uso):**
* [[Extrator_Workers_e_HTML]]
* [[Motor_Calculo_Pandas]]
* [[Gerador_Tarefas_Scraping]]
* **Bibliotecas Externas:** `fastapi`, `uvicorn`, `pydantic`.
