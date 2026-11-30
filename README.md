# Hub Digital & Chatbot de Agendamento

SaaS multi-tenant para pequenos comércios baseados em atendimento agendado (barbearias, salões de beleza, clínicas de estética e fisioterapia), combinando **chatbot oficial na WhatsApp Cloud API**, **Backoffice Administrativo (Super Admin)** e **Painel do Lojista PWA Mobile-First**.

---

## Principais Funcionalidades

### Chatbot Oficial (WhatsApp Cloud API)
- **FAQ & Atendimento Conversacional com IA (`pydantic-ai`):** responde dúvidas sobre serviços, preços, horários, endereço e políticas a partir do contexto estruturado do estabelecimento — com suporte nativo a **áudio** (`BinaryContent` no `gemini-3.5-flash-lite`).
- **Agendamento Transacional Determinístico:** suporte a **múltiplos serviços e múltiplos profissionais** no mesmo atendimento, opção **"qualquer profissional disponível"**, *Reply Buttons*, *Interactive Lists* e **WhatsApp Flows criptografado** (`RSA-OAEP` SHA-256 + `AES-GCM`).
- **Prevenção Matemática contra Double Booking:** intervalos `TSTZRANGE` em `appointment_items` com constraint PostgreSQL `EXCLUDE USING gist (professional_id WITH =, time_slot WITH &&) WHERE (status NOT IN ('cancelled'))` + bloqueio pessimista `SELECT ... FOR UPDATE` ordenado por UUID.
- **Lembretes Automáticos (Templates Meta):** agendados no PostgreSQL e disparados via **Taskiq Scheduler** (`FOR UPDATE SKIP LOCKED`) com *Quick Reply Buttons* (`Confirmar`, `Remarcar`, `Cancelar`) tratados automaticamente pelo webhook.
- **Transbordo Humano (Handoff):** pausa o bot via flag no Redis (`handoff:{tenant_id}:{customer_phone}`) com TTL configurável, persistindo as mensagens para acompanhamento e resposta pelo painel.
- **Confiabilidade na Ingestão:** validação HMAC-SHA256 (`X-Hub-Signature-256`), idempotência por `wamid` no Redis (TTL 24h), retorno imediato `200 OK` e **debounce atômico com Lua no Redis** (2–4s) para agrupar rajadas consecutivas de mensagens.

### Backoffice Administrativo (`/admin`)
- Gestão multi-tenant exclusiva para `super_admin`: métricas globais (tenants ativos/suspensos, agendamentos do mês, status/fila Redis), onboarding atômico de estabelecimento + proprietário (`owner`), planos e limites (`max_professionals`, `max_monthly_appointments`), suspensão imediata e configuração da WhatsApp Cloud API por estabelecimento.

### Painel do Lojista PWA Mobile-First (`/app`)
- **Agenda (`/app/agenda`):** visão diária com seletor rápido de data e profissional, **Optimistic Updates** no TanStack Query para confirmar/concluir/cancelar e *Drawers* bottom-sheet para **agendamento de balcão** (cadastro inline do cliente) e **bloqueio rápido** de horário.
- **Catálogo (`/app/catalogo`):** gestão de serviços (preço em centavos, duração, buffer), profissionais (serviços vinculados e grade semanal) e **FAQ do Chatbot**.
- **Atendimento (`/app/handoffs`):** fila de conversas pausadas com histórico recente, envio de resposta rápida pelo painel e botão **"Devolver ao bot"**.
- **Ajustes (`/app/ajustes`):** perfil, políticas de cancelamento, horários de funcionamento e feriados.

---

## Arquitetura

Monólito Modular com **Arquitetura Hexagonal (Ports & Adapters)** e isolamento estrito de canais — nenhum módulo de negócio (`src/app/modules/`) importa código de canais (`src/app/channels/`), deixando o domínio pronto para futuras integrações (Instagram DM e Google Perfil da Empresa).

```mermaid
flowchart LR
    WA["WhatsApp Cloud API"] -->|"Webhook HMAC + Flows"| CH["channels/whatsapp"]
    CH -->|"MensagemCanonica"| TK["Taskiq (Redis Stream)"]
    TK -->|"Lua Debounce (2-4s)"| ORCH["modules/conversation\nState Machine + Pydantic AI"]
    ORCH -->|"Catalog & Slots"| CORE["modules/tenants, catalog, scheduling"]
    CORE --> PG[("PostgreSQL 18\npgvector + btree_gist + uuidv7()")]
    ORCH --> RD[("Redis 7\nDebounce + Handoff + Refresh")]
    ORCH -->|"RespostaRica via ChannelSenderPort"| CH
    WEB["Frontend PWA / Backoffice\nReact 19 + TanStack Router/Query"] -->|"HttpOnly Cookies"| API["FastAPI /api/v1/*"]
    API --> CORE
```

---

## Stack Tecnológica

| Camada | Tecnologias |
| :--- | :--- |
| **Backend** | Python 3.14 (`uv`), FastAPI, Pydantic v2, `orjson`, `httpx2` |
| **Banco de Dados** | PostgreSQL 18 (`pgvector/pgvector:pg18`, `uuidv7()`, `btree_gist`), SQLAlchemy 2.0 async (`asyncpg`), Alembic async |
| **Filas, Cache & Scheduler** | Redis 7 (`redis.asyncio`), Taskiq (`RedisStreamBroker`, `ORJSONSerializer`, `TaskiqScheduler`, `taskiq-fastapi`) |
| **IA Conversacional** | `pydantic-ai` (`google-gla:gemini-3.5-flash-lite` configurável via `LLM_MODEL`) |
| **Autenticação & Segurança** | JWT (access + refresh) em cookies `HttpOnly` (`SameSite=Lax`), rotação no Redis, Argon2 (`pwdlib`), Fernet & RSA-OAEP/AES-GCM (`cryptography`), RBAC (`super_admin` \| `owner` \| `staff`) |
| **Frontend (`web/`)** | Vite 8 (`import.meta.dirname`), React 19, TypeScript 7, TanStack Router (file-based), TanStack Query, Tailwind CSS v4, shadcn/ui (`base-nova` / `@base-ui/react`), Orval 8 |
| **Qualidade** | `pytest` (`pytest-asyncio`), `ruff`, `pyrefly`, `oxlint` |

---

## Estrutura de Pastas

```text
hub-agendamento/
├── alembic/                         # Migrations async (0001..0003)
├── src/app/
│   ├── main.py                      # Factory FastAPI + lifespan + CORS + /health
│   ├── config.py                    # Pydantic Settings
│   ├── shared/                      # DB, Redis, Taskiq broker, httpx2, security, schemas canônicos
│   ├── modules/
│   │   ├── auth/                    # User, cookies HttpOnly, rotação Redis, RBAC
│   │   ├── tenants/                 # Estabelecimentos, canais, horários, feriados, Admin Backoffice
│   │   ├── catalog/                 # Serviços, profissionais, escalas, bloqueios, FAQ
│   │   ├── scheduling/              # Motor de slots, reservas GiST, lembretes cron
│   │   └── conversation/            # Debounce Lua, state_machine, handoff, agente Pydantic AI
│   ├── channels/
│   │   ├── base.py                  # Protocol ChannelAdapter & ChannelRegistry
│   │   ├── whatsapp/                # Webhook, Graph API client, adapter, Flows criptografados
│   │   ├── instagram/               # Placeholder futuro
│   │   └── google_business/         # Placeholder futuro
│   └── scripts/
│       └── seed_super_admin.py      # Seed CLI idempotente de super_admin
├── tests/
│   ├── unit/                        # Slot engine, segurança, webhook, Flows, agente, state machine
│   └── integration/                 # Concorrência double booking (PG18), debounce Redis, Admin/App E2E
├── web/                             # Frontend React + TanStack Router/Query + shadcn/ui + Orval
│   ├── public/manifest.webmanifest  # Manifesto PWA
│   ├── orval.config.ts              # Gerador de SDK tipado via OpenAPI
│   └── src/
│       ├── api/                     # mutator.ts (credentials: include + refresh 401) + generated/
│       └── routes/                  # login.tsx, _admin/admin/*, _app/app/*
├── docker-compose.yml               # PostgreSQL 18 (pgvector) + Redis 7
└── pyproject.toml
```

---

## Pré-requisitos

- **Python 3.14+** e [`uv`](https://docs.astral.sh/uv/)
- **Node.js 20+** e `npm`
- **Docker** (Docker Desktop ou Colima) para PostgreSQL 18 e Redis 7

---

## Começando (Ambiente Local)

### 1. Variáveis de ambiente e infraestrutura

```bash
cp .env.example .env
docker compose up -d
```

### 2. Instalar dependências do backend, aplicar migrations e criar o Super Admin

```bash
uv sync
uv run alembic upgrade head
uv run python -m app.scripts.seed_super_admin
```

> Credenciais padrão do seed (configuráveis via `SUPER_ADMIN_EMAIL` e `SUPER_ADMIN_PASSWORD` no `.env`):
> `admin@hubagendamento.local` / `Admin@123456`

### 3. Subir a API, Worker e Scheduler

```bash
# Terminal 1 — API FastAPI (http://localhost:8000 | Swagger: /docs | Health: /health)
uv run uvicorn app.main:app --reload

# Terminal 2 — Worker Taskiq (webhooks, debounce e orquestrador IA)
uv run taskiq worker app.shared.broker:broker app.modules.conversation.tasks app.modules.scheduling.tasks

# Terminal 3 — Scheduler Taskiq (disparo periódico de lembretes)
uv run taskiq scheduler app.shared.broker:scheduler app.modules.scheduling.tasks
```

### 4. Subir o Frontend (`web/`)

```bash
cd web
npm install
npm run dev
```

Acesse `http://localhost:5173/login`:
- Logue como **Super Admin** para acessar `/admin` e `/admin/tenants`, criar um estabelecimento + proprietário (`owner`) e vincular o WhatsApp.
- Logue como **Proprietário (`owner`)** ou **Equipe (`staff`)** para operar o painel mobile-first em `/app/agenda`, `/app/catalogo`, `/app/handoffs` e `/app/ajustes`.

---

## Rotas Principais da API

| Grupo | Prefixo | Proteção |
| :--- | :--- | :--- |
| **Infra** | `GET /health` | Pública |
| **Autenticação** | `/api/v1/auth/{login,refresh,logout,me}` | Cookies `HttpOnly` (fallback `Bearer`) |
| **Backoffice Admin** | `/api/v1/admin/{metrics,tenants,...}` | `super_admin` |
| **Painel do Lojista** | `/api/v1/app/{appointments,blocks,services,professionals,faqs,handoffs,tenant,business-hours,holidays,customers,users}` | `owner` / `staff` (escopo estrito de `tenant_id`) |
| **Webhooks Meta** | `/webhooks/whatsapp` e `/webhooks/whatsapp/flows` | HMAC-SHA256 (`X-Hub-Signature-256`) + RSA/AES-GCM |

---

## Comandos de Desenvolvimento & Qualidade

### Backend
```bash
# Testes unitários e de integração (PostgreSQL 18 + Redis 7)
uv run pytest

# Lint e formatação
uv run ruff check . --fix && uv run ruff format .

# Checagem estática de tipos
uv run pyrefly check

# Nova migration Alembic
uv run alembic revision --autogenerate -m "descricao"
uv run alembic upgrade head
```

### Frontend (`web/`)
```bash
cd web

# Regenerar SDK e hooks TanStack Query a partir do OpenAPI do FastAPI (com API rodando)
npm run api:gen

# Type-check (tsc -b) e build de produção (Vite 8)
npm run build

# Lint (oxlint)
npm run lint
```
