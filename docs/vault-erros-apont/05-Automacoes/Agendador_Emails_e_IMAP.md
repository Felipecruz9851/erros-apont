---
modulo: "Agendador_Emails_e_IMAP"
tipo: "automacao"
linguagem: "python/typescript"
data_atualizacao: 2026-12-01
tags: [agendador, scheduler, imap, enviados, criptografia, email, automacao]
---

# Módulo: Agendador Automático de E-mails & Cópia IMAP em Enviados

**Responsabilidade:** Executar automaticamente o pipeline completo de extração da intranet e disparo de e-mails nos horários programados enquanto o servidor FastAPI estiver online, além de gravar uma cópia RFC 2822 de cada e-mail enviado na pasta "Enviados" da caixa de correio via protocolo IMAP (`APPEND`).

## Arquitetura e Segurança

1. **Armazenamento Criptografado de Credenciais (`backend/app/services/scheduler_service.py`)**
   - A senha de acesso à intranet é criptografada em repouso via **AES-256-GCM** (`pycryptodomex`) com chave aleatória de 32 bytes persistida em `./backend/storage/.scheduler.key` (com fallback autenticado HMAC-SHA256).
   - A configuração e os agendamentos ficam em `./backend/storage/scheduler_config.json`, e o histórico das últimas 100 execuções em `./backend/storage/scheduler_history.json` (todos ignorados no `.gitignore`).
   - Endpoints `GET` nunca expõem a senha em texto claro; apenas indicam `has_intranet_credentials` e `intranet_username`.

2. **Loop Contínuo em Background (`lifespan` em `backend/main.py`)**
   - Iniciado automaticamente com o servidor FastAPI e encerrado no shutdown.
   - Verifica a cada 15 segundos os agendamentos ativos cujo horário (`HH:MM`), dia da semana (`0..6`) e regra de feriados (`feriados.txt`) coincidam com o horário do servidor.
   - Deduplica disparos no mesmo minuto via `last_triggered_slot` persistido antes da execução.
   - Serializa execuções com `asyncio.Lock` para evitar sobrecarga de scraping na intranet.

3. **Cópia Automática na Pasta "Enviados" via IMAP (`backend/app/services/email_service.py`)**
   - Após envio SMTP bem-sucedido (com cabeçalhos `Date` e `Message-ID` gerados em `send_email`), se `save_copy_to_sent` estiver ativo, executa `IMAP APPEND` com flag `(\Seen)`.
   - **Auto-derivação:** quando `IMAP_HOST` fica vazio e `SMTP_HOST` começa com `smtp.` (ex.: `smtp.claramail.com.br`), deriva automaticamente `imap.<dominio>` (`imap.claramail.com.br`), reutilizando `SMTP_USER` e `SMTP_PASSWORD`.
   - **Detecção da pasta Enviados:** prioriza a flag RFC 6154 `\Sent` via `IMAP LIST` e utiliza heurística de nomes (`Enviados`, `Sent`, `Sent Items`, `INBOX.Sent`, etc.) ou pasta configurada manualmente.
   - **Resiliência:** falha na cópia IMAP não invalida o status `SENT` do envio SMTP; registra aviso no resultado e no log.

## Dependências (Grafo)
**⬅️ Quem chama este módulo (Entrada):**
* [[Interface_Login_e_Resultados]] (`SchedulerManager.tsx`, `EmailDispatcher.tsx`)
* [[Rotas_FastAPI_e_Sessao]] (`backend/app/api/scheduler.py`)

**➡️ Quem este módulo chama (Saída/Uso):**
* [[04-Infra-Dados/Extrator_Workers_e_HTML]] (`ExtractionWorker`)
* [[03-Dominio-Calculos/Motor_Calculo_Pandas]] (`calculation_engine.load_feriados`)
* `orchestrator._run_stages` e `email_service.dispatch_for_contacts`
