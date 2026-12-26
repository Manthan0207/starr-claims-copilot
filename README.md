# Starr Claims Copilot

Helps claims officers at a health insurer decide claims faster. It reads scanned bills and discharge summaries, calculates the payable amount from the policy rules, checks for fraud and shows the evidence for every value. The officer makes the decision, which is then recorded in the core system.

**Live demo:** https://starr-claims-copilot-blond.vercel.app

| Test login | Password | Can do |
|---|---|---|
| `officer@starr.example` | `starr-demo-2027` | Review and decide claims |
| `lead@starr.example` | `starr-demo-2027` | Also change a saved decision |

Other documents: [Architecture](ARCHITECTURE.md) · [Discovery and rollout plan](docs/ROLLOUT.md) · [Changelog](CHANGELOG.md)

## Try it in two minutes

1. Log in as the officer and open **CLM008**. The bill total does not match its lines. Choose **See evidence** to see it on the page.
2. Open **Calculation** to see the payable amount, reason and clause for every line.
3. Open **Ask** and type a question about the claim.
4. Override the decision with a reason. It is sent to the core system and read back to confirm.
5. **Audit log** shows each step.

## Feature status

| | Feature | Status |
|---|---|---|
| M1 | Discovery, architecture, rollout plan | Done |
| M2 | Upload, page classification, extraction, retries, progress, adding a missing file later | Done |
| M3 | Rules engine with a reason and clause per line; clause explanations with checked quotes | Done |
| M4 | Duplicate bills, impossible dates, total mismatch, name or age mismatch | Done |
| M5 | Queue, source highlights, overrides with reasons, turnaround metrics | Done |
| M6 | SOAP adapter: sessions, retries, idempotency, reconciliation | Done |
| M7 | Day-care claims and non-network co-pay from 1 Jan 2027 | Done |
| G1 | Reproducible evaluations | Done |
| G2 | Audit trail that cannot be edited | Done |
| Bonus | Chat limited to one claim's documents, with streamed answers | Done |
| Bonus | Docker Compose install | Done, tested on every push |
| Bonus | Hindi pages | Works on one printed-style sample of our own. Not measured on real Hindi handwriting |

## Accuracy

Run with `uv run python -m evals.run`. The full report, with every case, is in [backend/evals/results/latest.json](backend/evals/results/latest.json) and on the **Accuracy** page.

### Change request, before and after

14 new claims of our own: day-care, non-network, both together, and the 31 December cut-off. The expected amounts were worked out step by step from the client's text, without using the rules engine. "Before" runs the same claims with the 2026 rules.

| | Before (2026.1) | After (2027.1) |
|---|---|---|
| Decision accuracy | 78.6% | 100% |
| Payable amount exact | 28.6% | 100% |
| Average payable error | ₹3,988 | ₹0 |
| Claim type accuracy | 42.9% | 100% |

### Starr's 20 known claims

| | Result |
|---|---|
| Decision accuracy | 20 of 20 |
| Payable amount exact | 20 of 20, average error ₹0 |
| F1 for name, admission date, discharge date, diagnosis, total | 1.00 each |
| Clauses cited match the answer key | 20 of 20 |
| Planted fraud caught | 2 of 2, with 0 false alarms |
| Same result with 2026.1 only and with both versions | Yes |

**How far to trust these numbers.** The 20 known claims were used while building, so they show the rules match Starr's answers but do not predict accuracy on new claims. The 14 new claims are drawn by our own code and are cleaner than real scans.

### Time and cost

| | Result |
|---|---|
| Reading all pages of a claim, times added up | 24 s median, 34 s longest, on a laptop reading 4 pages at once |
| Live site, one new claim through the test hook | 17 s from sending to result |
| Live site, five new claims sent together | 14 to 47 s, all correct |
| Rules and fraud checks | Under 1 ms |
| Reading cost | ₹0 for clear pages: OCR runs on our own server |
| Model cost | About ₹0.14 a claim at paid prices, mostly clause explanations. Measured on 34 claims, at ₹90 to the dollar. The demo uses the free tier |

## Run it yourself

### With Docker

The app, database and files all stay on your machine.

```bash
cp .env.example .env    # set APP_SECRET and CORE_PASSWORD
docker compose up --build
```

Open http://localhost:8080 and log in with the test logins above.

### On Vercel

The website and the server are two services in one project, described in `vercel.json`.

1. Create a Supabase project in Mumbai (`ap-south-1`) and fill in `.env`.
2. Run `uv run python -m app.setup --pack` once from `backend` to create the tables, test logins and sample claims.
3. Import the repository in Vercel and keep the root directory unchanged.
4. Add the settings from `.env`, with `WORKER_MODE=http` and a separate random `CRON_SECRET`.
5. Turn on **Enable access to System Environment Variables** and deploy again. The server does not start without it.

### For development

You need Python 3.12, [uv](https://docs.astral.sh/uv/), Node 22 and a Postgres database.

```bash
cp .env.example .env    # fill in the values; each one is explained in the file

cd backend
uv sync
uv run python -m app.setup --pack    # tables, test logins and the 60 sample claims
uv run uvicorn app.main:app --reload

cd ../frontend                       # in a second terminal
npm install
npm run dev
```

Tests and checks:

```bash
cd backend
uv run pytest               # starts its own temporary Postgres
uv run python -m evals.run  # add --fresh to read every page again
uv run ruff check .
```

## Test hook

Turned on with `ENABLE_EVAL_HOOK=true`.

```bash
curl -X POST "$URL/api/eval/claims" -H "Content-Type: application/json" -d '{
  "claim_id": "TEST-1",
  "policy_number": "STH2400444",
  "files": ["https://example.com/bill.pdf"],
  "network": true
}'
# {"status_url": "..."}
```

Reading the status URL returns:

```json
{
  "status": "ready",
  "result": {
    "decision": "partial",
    "payable_amount": 24000,
    "claim_type": "inpatient",
    "fields": {
      "patient_name": "...",
      "admission_date": "2026-11-21",
      "discharge_date": "2026-11-27",
      "diagnosis": "...",
      "total_billed": 51950
    },
    "fraud_flags": []
  }
}
```

Sending the same `claim_id` again processes the claim from the start, unless an officer has already decided it. A decided claim keeps its result. The same bill under a different `claim_id` is reported as a duplicate.

## Built with

| Part | Technology |
|---|---|
| Website | React, TypeScript, Vite |
| Server | Python 3.12, FastAPI |
| Database and queue | PostgreSQL (Supabase for the demo) |
| AI for reading | RapidOCR neural networks on our own server; Gemini 3.5 Flash-Lite for pages OCR cannot read with confidence |
| AI for officers | Gemini 3.5 Flash-Lite explains each clause and answers questions about a claim |
| Decisions and fraud checks | Dated Python rules taken from the policy wordings, so the same claim always gets the same amount |
| Core system | SOAP client with sessions, retries and idempotency |
| Hosting | Vercel and Supabase for the demo, Docker Compose on-prem |

## Folders

```
backend/app/rules        Dated policy rules and the calculation
backend/app/extraction   OCR, page classification, field extraction
backend/app/fraud        Fraud checks
backend/app/core         SOAP client
backend/app/llm          Model calls: unclear pages, clause explanations, chat
backend/app/services     Job queue, pipeline, storage, audit
backend/app/api          HTTP routes
backend/evals            Evaluation cases, runner and results
backend/tests            Unit and integration tests
frontend/src             Officer workbench
```

## Known limits

- OCR rules were built on the layouts in the sample pack. A very different hospital layout may need the model or an officer.
- Real handwriting has not been measured. The handwritten samples in the pack use a handwriting font.
- Starr's hospital network list is not connected. When a claim does not include the status, the officer sets it once and the app remembers it for that hospital.
- A wrong policy number cannot be corrected on a saved claim. The claim has to be sent again under a new number.
- A bill with no admission or discharge date, such as one from an outside pharmacy, always goes to an officer.
- The demo runs on free plans with monthly limits. They are enough for a demo and not for real volume.
- The model's free tier allows a limited number of calls a minute. When it is reached, claims still finish; the officer sees rule-based clause text and the model explanation follows later.
- The demo uses Google's Gemini free tier, which is suitable only for made-up data. See [data residency](docs/ROLLOUT.md#data-residency).

## AI usage log

**Building it**

I built this with Claude Code as my coding assistant. I directed the work and tested the result; it wrote the code, tests and documents from the brief and my instructions.

| Part | What I did | What Claude Code did |
|---|---|---|
| Planning | Set the goals, the coding standards and the free-services-only limit; chose the hosting | Proposed the architecture and the step-by-step plan |
| Building | Set up the repository, database and API keys; asked for changes as the app grew | Wrote the code, tests and documents |
| Testing | Tried new claims by hand, including one with missing files | Wrote the automated tests and the 14 new claims for the rule change |
| Improving | Asked for streamed chat answers, paging, loading indicators and a clearer design; found the claim number field problem | Made the changes and fixed the problems |
| Security | Asked for repeated security and speed checks | Reviewed the code and fixed what it found |
| Release | Deployed the app on Vercel | Checked the live site |

**Inside the product**

| Feature | Model | Limit |
|---|---|---|
| Pages OCR cannot read | Gemini 3.5 Flash-Lite | Totals are checked again by code |
| Clause explanations | Gemini 3.5 Flash-Lite | Quotes must match the policy word for word |
| Claim chat | Gemini 3.5 Flash-Lite | One claim's data; cannot change amounts |

No model decides an amount, a decision or a fraud flag.
