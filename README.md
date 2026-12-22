# Dellivery NDR Recovery

A human-supervised NDR recovery pilot: FastAPI backend, TMS integration, customer web chat, and an ops console.

## Local development (Windows)

1. Edit the existing `.env.local` or create it from `.env.example`. Use one `NAME=value` assignment per line.
2. Set `TMS_API_KEY` to a fresh sandbox key and set an `OPS_API_TOKEN`. Do not paste credentials into chat or commit `.env.local`.
3. Generate an encryption key and put it in `APP_ENCRYPTION_KEY`:

   ```powershell
   python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
   ```

4. Install and start the backend:

   ```powershell
   py -3.15 -m venv .venv
   .\.venv\Scripts\Activate.ps1
   python -m pip install -r backend\requirements.txt
   python -m uvicorn app.main:app --app-dir backend --reload --port 8000
   ```

5. In another terminal, install and start the frontend:

   ```powershell
   Set-Location frontend
   npm install
   npm run dev
   ```

6. Open `http://localhost:3000`, enter the configured ops token, and select **Sync TMS**. The customer chat is opened from a shipment's case view.

The API defaults to SQLite for local development. Set `DATABASE_URL` to PostgreSQL for a persistent deployment. The backend creates its tables at startup and applies small compatibility migrations for an existing local database. Use Alembic migrations before a production Supabase rollout.

## Evaluation API

Set `EVAL_API_ENABLED=true` only in the evaluation environment. The required hooks are:

- `POST /api/eval/conversations` — JSON body `{"awb":"…","tms_api_key":"…"}`.
- `POST /api/eval/conversations/{conversation_id}/messages` — JSON body `{"text":"…"}`.

The per-conversation TMS key, pending recovery details, action payloads/responses, and original chat messages are encrypted at rest using `APP_ENCRYPTION_KEY`. The database stores a masked message copy for operator views; the customer chat decrypts its own thread for display. Preserve the same encryption key across restarts and back it up securely.

## Tests

```powershell
Set-Location backend
python -m pytest -q
python scripts\evaluate_samples.py
```

The sample evaluator is offline and uses simulated TMS writes; its score is not a measure of live delivery success. Its zero model-cost estimate reflects the deterministic, rule-based pilot and excludes hosting, messaging, and operator costs.

## Data and credentials

`.env.local`, `data/raw/`, local databases, Python caches, and the frontend build output are ignored by Git. Do not commit raw TMS responses or customer data. Historical local messages are encrypted during upgrade and shown as redacted in the ops view. The challenge pack under `1797841775583-dellivery_pack_v1.1/` is the supplied local fixture.

## Current limitations

- The customer channel is a web-chat simulator; it does not send actual WhatsApp messages.
- The in-process rate limiter coordinates requests within one backend process, not across multiple deployed replicas.
- Re-attempt success is `null` until delivery completion events are ingested from the TMS.
- Brand-specific policy configuration and outbound voice are not enabled in the first pilot.
- Sandbox pincode/write schemas and lost-response idempotency still require a controlled live verification.
