# AGENTS.md — Hub Digital & Chatbot de Agendamento

## Contexto do Produto
SaaS multi-tenant para pequenos comércios de atendimento agendado (barbearias, salões, estética, fisioterapia).
- **MVP:** Chatbot oficial na WhatsApp Cloud API para FAQ + agendamento com interações ricas (Reply Buttons, Interactive Lists, WhatsApp Flows), lembretes via Templates, transbordo humano (handoff), Backoffice Administrativo (`super_admin`) e Painel do Lojista PWA Mobile-First (`owner`/`staff`).
- **Expansão futura:** Instagram (DM/Bio) e Google Perfil da Empresa. O domínio deve ser 100% agnóstico de canal.

## Stack Obrigatória
### Backend (`src/app/`)
- **Runtime:** Python 3.14+ gerenciado com `uv`
- **API:** FastAPI + Pydantic v2 (serialização JSON nativa do Pydantic) + `orjson` para Taskiq/Redis/payloads
- **Banco:** PostgreSQL 18+ (`pgvector/pgvector:pg18`, `uuidv7()` nativo para PKs + `btree_gist` para `EXCLUDE USING gist`) + SQLAlchemy 2.0 async (`asyncpg`) + Alembic async (**NÃO usar SQLModel**)
- **Filas & Cache:** Redis (`redis.asyncio`) + Taskiq (`RedisStreamBroker` + `ORJSONSerializer` + `taskiq-fastapi`)
- **HTTP & IA:** `httpx2` (async) + `pydantic-ai` (`google-gla:gemini-3.5-flash-lite` configurável via `LLM_MODEL`)
- **Auth:** `src/app/modules/auth/` — JWT (access + refresh) em cookies `HttpOnly`, `SameSite=Lax`, rotação de refresh token no Redis e RBAC (`super_admin` | `owner` | `staff`)
- **Qualidade:** `pytest` (`pytest-asyncio`), `ruff`, `pyrefly`

### Frontend (`web/`)
- **Build & Runtime:** Vite 8 (`import.meta.dirname`), React 19, TypeScript
- **Roteamento & Dados:** **TanStack Router** (file-based em `web/src/routes/`), **TanStack Query** e geração de SDK/hooks via OpenAPI (`orval` / `npm run api:gen`)
- **UI & Estilos:** **Tailwind CSS v4** + **shadcn/ui** (`base-nova` / `@base-ui/react`)

## Regras Arquiteturais Invioláveis
1. **Isolamento de Canais:** Nada em `src/app/modules/` pode importar de `src/app/channels/`. Toda comunicação passa pelo contrato `ChannelAdapter` (`channels/base.py`) usando `MensagemCanonica` e `RespostaRica`.
2. **Multi-tenancy Estrito:** Todas as tabelas de negócio possuem `tenant_id` (UUID). Em `users`, `tenant_id` é nullable exclusivamente para `role == 'super_admin'`. Nenhuma rota `/api/v1/app/*` aceita `tenant_id` arbitrário sem validar contra o `tenant_id` do usuário autenticado.
3. **100% Async:** Todo I/O (DB, Redis, HTTP, LLM, Taskiq) deve ser `async/await`.
4. **Orquestração Híbrida:** `pydantic-ai` cuida de FAQ e intenções abertas via tools tipadas; `state_machine.py` controla o fluxo transacional de agendamento e a flag de handoff humano no Redis (`handoff:{tenant_id}:{customer_phone}`).
5. **Confiabilidade:**
   - Webhook WhatsApp: validar `X-Hub-Signature-256` (HMAC-SHA256), checar idempotência por `wamid` no Redis (TTL 24h) e retornar `200 OK` imediatamente após enfileirar.
   - Debounce: agrupar mensagens consecutivas no Redis por 2–4s antes de acionar o orquestrador.
   - Anti-double-booking: usar `TSTZRANGE` + `EXCLUDE USING gist (professional_id WITH =, time_slot WITH &&) WHERE (status NOT IN ('cancelled'))` em `appointment_items` + `SELECT ... FOR UPDATE`.
6. **Regras de Frontend (preparo para futura migração para TanStack Start):**
   - Usar exclusivamente *File-Based Routing* em `web/src/routes/`.
   - Não acessar `window`/`localStorage` no corpo de renderização dos componentes.
   - Autenticação via **cookies `HttpOnly`** com `credentials: "include"` (evitar JWT em `localStorage`).

## Comandos Úteis
### Backend
- Subir infra: `docker compose up -d`
- Rodar testes: `uv run pytest`
- Lint & format: `uv run ruff check . --fix && uv run ruff format .`
- Type check: `uv run pyrefly check`
- Migrations: `uv run alembic revision --autogenerate -m "msg"` / `uv run alembic upgrade head`
- Seed Super Admin: `uv run python -m app.scripts.seed_super_admin`

### Frontend (`web/`)
- Dev: `cd web && npm run dev`
- Gerar SDK tipado do FastAPI: `cd web && npm run api:gen`
- Build/Type-check: `cd web && npm run build`
