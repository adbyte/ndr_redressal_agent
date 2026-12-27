# Dellivery NDR Recovery Engine

One recovery workflow serves the customer simulator, evaluator API, and operator console. PostgreSQL stores the decisions and action evidence. The TMS remains authoritative for courier state.

```mermaid
flowchart LR
  R[Reviewer] --> W[Next.js on Vercel]
  O[Authenticated operator] --> W
  C[Customer simulator or evaluator] --> W
  W -->|Same-origin API rewrites| A[FastAPI on Vercel]
  A -->|Public replay| I[Disposable SQLite]
  A -->|Recovery workflow and policy| P[(Supabase Postgres)]
  A -->|Sandbox reads and verified writes| T[Dellivery TMS]
  A -.->|Optional minimized interpretation| G[Gemini]
  S[Supabase Cron and Vault] -->|Authenticated tick| A
```

- [Architecture and trust boundaries](docs/architecture.md)
- [Discovery and pilot measures](docs/discovery.md)
- [Release and demo checklist](docs/RELEASE_CHECKLIST.md)
- [API reference](docs/API_REFERENCE.md) and [test evidence](docs/TEST_REPORT.md)
