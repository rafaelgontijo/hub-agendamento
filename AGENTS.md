# AGENTS.md — Hub Digital & Chatbot de Agendamento

## Contexto do Produto
SaaS multi-tenant para pequenos comércios de atendimento agendado (barbearias, salões, estética, fisioterapia).
- **MVP:** Chatbot oficial na WhatsApp Cloud API para FAQ + agendamento com interações ricas (Reply Buttons, Interactive Lists, WhatsApp Flows), lembretes via Templates e transbordo humano (handoff).
- **Expansão futura:** Instagram (DM/Bio) e Google Perfil da Empresa. O domínio deve ser 100% agnóstico de canal.

## Stack Obrigatória
- **Runtime:** Python 3.14+ gerenciado com `uv`
- **API:** FastAPI + Pydantic v2 (serialização JSON nativa do Pydantic) + `orjson` para Taskiq/Redis/payloads
- **Banco:** PostgreSQL (`pgvector` + `btree_gist`) + SQLAlchemy 2.0 async (`asyncpg`) + Alembic async (**NÃO usar SQLModel**)
- **Filas & Cache:** Redis (`redis.asyncio`) + Taskiq (`RedisStreamBroker` + `ORJSONSerializer` + `taskiq-fastapi`)
- **HTTP & IA:** `httpx2` (async) + `pydantic-ai`
- **Qualidade:** `pytest` (`pytest-asyncio`), `ruff`, `pyrefly`

## Regras Arquiteturais Invioláveis
1. **Isolamento de Canais:** Nada em `src/app/modules/` pode importar de `src/app/channels/`. Toda comunicação passa pelo contrato `ChannelAdapter` (`channels/base.py`) usando `MensagemCanonica` e `RespostaRica`.
2. **Multi-tenancy:** Todas as tabelas de negócio possuem `tenant_id` (UUID).
3. **100% Async:** Todo I/O (DB, Redis, HTTP, LLM, Taskiq) deve ser `async/await`.
4. **Orquestração Híbrida:** `pydantic-ai` cuida de FAQ e intenções abertas via tools tipadas; `state_machine.py` controla o fluxo transacional de agendamento e a flag de handoff humano no Redis (`handoff:{tenant_id}:{customer_phone}`).
5. **Confiabilidade:**
   - Webhook WhatsApp: validar `X-Hub-Signature-256` (HMAC-SHA256), checar idempotência por `wamid` no Redis (TTL 24h) e retornar `200 OK` imediatamente após enfileirar.
   - Debounce: agrupar mensagens consecutivas no Redis por 2–4s antes de acionar o orquestrador.
   - Anti-double-booking: usar `TSTZRANGE` + `EXCLUDE USING gist (professional_id WITH =, time_slot WITH &&) WHERE (status NOT IN ('cancelled'))` + `SELECT ... FOR UPDATE`.

## Comandos Úteis
- Subir infra: `docker compose up -d`
- Rodar testes: `uv run pytest`
- Lint & format: `uv run ruff check . --fix && uv run ruff format .`
- Type check: `uv run pyrefly check`
- Migrations: `uv run alembic revision --autogenerate -m "msg"` / `uv run alembic upgrade head`

## Plano de Execução
1. **Fase 1 — Bootstrap:** `config.py`, `shared/{db,redis,broker,http_client}.py`, `main.py`, `alembic/env.py`.
2. **Fase 2 — Core & Banco:** Models SQLAlchemy 2.0 (`tenants`, `catalog`, `scheduling` com `EXCLUDE USING gist`), motor de slots e testes de concorrência.
3. **Fase 3 — WhatsApp & Ingestão:** `channels/base.py`, webhook HMAC + idempotência `wamid`, `debounce.py` e client `httpx2`.
4. **Fase 4 — Orquestrador & IA:** `state_machine.py` (com handoff), `agent.py` e `tools.py` integrados às tasks do Taskiq.
5. **Fase 5 — Flows & Lembretes:** `flows.py` (RSA-OAEP/AES-GCM) e lembretes no Taskiq Scheduler.
