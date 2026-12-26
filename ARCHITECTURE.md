# Architecture

The copilot reads claim documents, calculates the payable amount from dated policy rules, checks for fraud and gives a claims officer a recommendation with its evidence. The officer decides. The decision is then written to Starr's core system.

One rule shaped the design: **a language model never decides an amount, a decision or a fraud flag.** Those come from plain code that gives the same answer every time.

## System diagram

```mermaid
flowchart LR
    officer([Claims officer]) --> web[Officer workbench<br/>React]
    tests([Automated tests]) --> hook[Test hook]
    web --> api[API<br/>FastAPI]
    hook --> api
    web -. direct upload .-> files[(File storage)]
    api --> db[(Postgres<br/>claims, jobs, audit)]
    db --> worker[Worker]
    worker --> ocr[OCR and field extraction]
    ocr --> files
    ocr -. unclear pages only .-> llm[Vision model]
    worker --> rules[Rules engine<br/>2026.1 and 2027.1]
    worker --> fraud[Fraud checks]
    worker --> explain[Clause explanation]
    explain -.-> llm
    worker --> soap[SOAP adapter]
    soap <--> core[(Starr core system)]
```

Dotted lines to the model are optional. With no model key, claims are still read, calculated and decided.

## What happens to a claim

1. **Receive.** The claim and one job per file are saved in one database transaction, and the caller gets an answer at once.
2. **Read.** Each page is turned upright, read by OCR and classified as bill, discharge summary, prescription, ID, lab report or other. Every value keeps its page and its position on that page.
3. **Look again if needed.** A page is read a second time in more detail only when something is missing or a bill does not add up. If that fails and a model key is set, the vision model reads the page. Its reading fills gaps, and it replaces OCR amounts only when that makes the bill add up better. If OCR could not even tell the page type, the model's reading is used for the whole page.
4. **Get the policy** from the core system, or from a recent saved copy.
5. **Calculate.** The last job to finish starts the calculation: fraud checks first, then the rules for the admission date.
6. **Explain.** The model describes how each clause applies and quotes it. This runs after the claim is ready, so it never delays a decision.
7. **Decide.** The officer accepts or overrides with a reason.
8. **Send to the core** through an outbox, then read the claim back and compare.

## What is kept out of the language model

| Task | Done by | Why |
|---|---|---|
| Payable amount, co-pay, limits, waiting periods | Rules engine | Must be exact, repeatable and testable |
| Approve, partial, reject or query | Rules engine | Must be explainable to a member or a regulator |
| Fraud flags | Code comparing extracted facts | A flag needs evidence, not an opinion |
| Which rule version applies | Admission date | Must not change with the day we process the claim |
| Reading a page OCR could not read | Model, then the same checks as OCR | Handwriting and Hindi need it |
| Explaining a clause in plain words | Model | Helps the officer; cannot change the result |
| Answering an officer's question | Model, using one claim's data | Convenience only |

Safeguards around the model:

- **Quotes are checked word for word** against the policy text. A quote that does not match is dropped, and the clause text chosen by the rules engine is shown instead.
- Page and clause references in chat answers are dropped if they do not exist in that claim.
- Document text is passed as data, with an instruction to ignore any commands inside it. Even if that failed, the model has no way to write an amount or a decision. It could still misread a page, which is why the officer sees which reader was used and can open the page.

## How an officer can trust a number

- Every bill line shows the billed amount, the payable amount, the reason and the clause.
- Every later step, such as a sub-limit or co-pay, shows the amount before and after.
- Every extracted value opens its source page with the value highlighted. Values read by the model highlight the whole page, because the model does not give a position.
- The result stores the rule version that produced it.

## Data model

| Table | Holds |
|---|---|
| `claims` | One row per claim: status, policy number, network status, assembled record |
| `documents`, `pages` | Files and pages: page type, extracted values with positions, reader used, problems found |
| `page_cache` | Reading results by file content, so an identical file is not read twice |
| `bill_keys` | Fingerprints of bills, used to find the same bill in another claim |
| `policies` | Saved copies of policies from the core system |
| `adjudications` | Every calculation with its rule version; one is marked current and old ones are kept |
| `explanations` | Clause explanations for one calculation |
| `decisions` | Officer decisions, overrides and reasons |
| `core_outbox`, `core_sessions` | Decisions to send with a fixed request id; shared SOAP session |
| `jobs` | Durable work queue: attempts, lock time, priority |
| `step_timings`, `llm_calls` | Time per step; model tokens and cost |
| `audit_log` | Every automated and human action. A database trigger blocks edits and deletes |
| `users` | Logins and roles |

```mermaid
erDiagram
    claims ||--o{ documents : has
    documents ||--o{ pages : has
    claims ||--o{ bill_keys : has
    claims ||--o{ adjudications : "calculated as"
    adjudications ||--o| explanations : "explained by"
    claims ||--o{ decisions : "decided by"
    decisions ||--|| core_outbox : "sent through"
    claims ||--o{ jobs : "worked on by"
    claims ||--o{ audit_log : "recorded in"
```

## Rules by date

`backend/app/rules/rulesets.py` lists rule versions with a start date. The engine picks the version from the **admission date**.

| | 2026.1 | 2027.1 |
|---|---|---|
| Admission date | Before 1 Jan 2027 | From 1 Jan 2027 |
| Day-care claim type | No | Yes: no room limit and no proportionate cut |
| Non-network hospital | No extra co-pay | 15% more, total co-pay at most 30% |

A claim admitted on 31 Dec 2026 is calculated with 2026.1 even if it is processed in February. A new version therefore cannot change claims already in the queue. A new policy year means a new entry in this list, never an edit to an old one.

The gold set gives the same results with the 2026.1 rules alone and with both versions in place.

## Core system adapter

- **Sessions.** One session is shared through the database. It is renewed before the 5 minute and 25 call limits, and again if the core says it has expired.
- **Retries.** Busy replies, timeouts and broken XML are retried with growing waits. Real errors such as an unknown policy are not retried.
- **Idempotency.** The request id is created with the decision and stored in the same transaction. A repeated send uses the same id, so the core cannot record it twice.
- **Reconciliation.** After sending, the claim is read back. It is marked confirmed only if the reference and the amount match; otherwise it shows as a mismatch. On the hosted version, a daily job resends decisions that never got through.

## When something fails

| Failure | Result |
|---|---|
| Worker stops halfway | The job's lock ends and another worker takes it. Pages already read are kept |
| One file cannot be read | The other files are used, and the claim goes to an officer as `query` |
| Core system is down | Retried; if it stays down the claim is marked failed with a retry button. The policy is never guessed |
| Policy not found | Sent to an officer as `query` with payable 0 |
| Model is down or over its limit | OCR results and rule-based clause text are used |

## Main trade-offs

| Choice | Gain | Cost |
|---|---|---|
| OCR first, model only for unclear pages | Clear pages stay on our server, cost nothing per page and give exact positions | Label rules must be extended for new hospital layouts |
| Job queue in Postgres instead of a message broker | One system to run and back up; a claim and its jobs are saved together | Would need review well beyond this volume |
| Vercel and Supabase for the demo | Free and quick to deploy | Processing time limits; the worker is started by web requests |
| Docker Compose for on-prem | Everything runs inside the insurer's network | The insurer runs it |
| Saved copy of each policy | Fewer slow core calls | A policy change can take hours to appear |
| Rules in code instead of an admin screen | Every change is reviewed and tested | A rule change needs a release |

## Assumptions

The policy wordings and the gold set do not settle these points. Starr should confirm them.

- `approve` is returned when only small non-payable items were removed and at least 95% of the bill is payable. The gold set approves at 98.5% and calls 90.9% partial.
- A claim with both a fraud flag and a waiting period is returned as `query` with payable 0, so that it is investigated first.
- When the discharge date is impossible, it is estimated from the billed room days. The printed date is kept and flagged.
- Each bill line is rounded to a rupee before adding, which is how the gold set behaves.

## Security

- Passwords are hashed and sessions are signed. Only a lead can change a saved decision.
- The test hook has no login, because its format is fixed. It is off unless `ENABLE_EVAL_HOOK=true`.
- File links sent to the hook cannot reach private addresses, and file size is limited.
- File storage is private. The browser gets short-lived links.
- Row level security is on for every table, so Supabase's public API cannot read them.

## Data residency

See [docs/ROLLOUT.md](docs/ROLLOUT.md#data-residency).
