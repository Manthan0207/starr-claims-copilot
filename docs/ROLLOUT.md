# Discovery and rollout plan

## The problem

Starr handles 40,000 claims a month. For each one an officer reads 10 to 40 pages, applies the policy, looks for fraud and decides. This takes 4 days, and the regulator wants it faster.

From the 60 sample claims and the 20 known answers:

- All files are scans or photos with no text inside, so every page must be read by OCR.
- Most of the work is arithmetic with fixed rules: room limits, proportionate cuts, non-payable items, co-pay. Code does this better than a person or a language model.
- Judgement is needed in few places: fraud signals, unclear pages, unusual exclusions. This is where officer time should go.

So the copilot prepares the claim and the officer decides. Nothing is paid without a person.

### Questions for Starr before the pilot

1. Where do the 4 days go: waiting in a queue, reading, or waiting for the hospital? We can shorten only the first two.
2. At what cut does `approve` become `partial`? We assumed 5%.
3. If a claim has a fraud signal and a waiting period, should it be queried or rejected?
4. Which system holds the hospital network list? Until we connect it, an officer sets the status once and the app remembers it for that hospital.
5. How large are the day-care, non-network and handwritten shares of the real volume?

## Pilot with 5 officers

| Stage | Length | What happens | Move on when |
|---|---|---|---|
| 0. Replay | 1 week | 500 closed claims are run and compared with the decisions already made | Every difference has a known cause |
| 1. Shadow | 1 week | 5 officers work as usual. The copilot runs on the same claims and its results are hidden until they decide | Payable amount matches on 95% of claims |
| 2. Assisted | 3 weeks | The same officers work in the workbench. A lead reviews every override and 10% of accepted claims | The targets below are met for 2 weeks |
| 3. Expand | 8 weeks | 5, then 20, then all officers, one plan at a time | Targets hold at each step |

The five officers: two experienced, two newer, and one who handles fraud. Each gets a one-hour session with real examples and a daily 15-minute call in the first week.

**Way back.** The current process stays in place during the pilot. If the tool is switched off, officers continue in the core system, because each confirmed decision is already there.

## Success metrics

| Metric | Today | Pilot target | Source |
|---|---|---|---|
| Received to decided, median | 4 days | Under 1 day | Metrics page |
| Officer time per claim | Measure in the shadow week | Half of the measured time | Metrics page |
| Payable amount equals the final amount | Measure in the replay week | 95% or more | Overrides, lead review |
| Wrong payment above INR 1,000 found in review | Measure in the replay week | Under 0.5% | Lead review |
| Override rate | New | Under 15%, each with a reason | Audit log |
| Planted or known fraud caught | Measure in the replay week | 90% or more | Replay set |
| Fraud flags that were wrong | New | Under 20% | Officer decisions |

A very low override rate is also a warning. It can mean officers accept results without checking, so the lead's 10% review continues after the pilot.

## Risks

| Risk | What we do |
|---|---|
| Officers trust a wrong number | Each value links to its source, unclear pages are marked, and a lead reviews samples |
| New hospital layouts are read badly | Totals are checked against the lines, problems go to an officer, and failures become new test cases |
| A rule is understood wrongly | Rules are plain code with tests, and Starr's medical and claims team signs off the test cases |
| Policy changes in the middle of the year | Dated rule versions; old claims keep their rules |
| Core system is slow or down | Shared session, retries, outbox and daily reconciliation |
| Fraud flags upset honest members | A flag asks for a review and never rejects by itself |
| Volume peaks | Work waits in a queue and workers can be added |
| The model provider changes or fails | Amounts and decisions do not depend on it |

### Capacity estimate

At 25 pages a claim, 40,000 claims are 1 million pages a month. The sample pages took about 4 seconds each on a laptop, so this is about 1,100 worker-hours, or 5 to 6 workers over 200 business hours. We would plan for 10 to handle peaks. This is a projection from synthetic pages and must be measured again in the replay week.

## How the January 2027 change was shipped

This project was started after the change request arrived, so there was no live queue to migrate. Both rule versions were built side by side, in the way a live system would need.

1. `2027.1` is a separate version beside `2026.1`. Neither edits the other.
2. The version is chosen by admission date, so a claim in the queue cannot change rules because of when it is processed.
3. The 20 known claims give the same results with the old rules alone and with both versions in place.
4. Added 14 cases with amounts worked out separately from the engine, including 31 December and 1 January.
5. The hook result gained only `claim_type`.
6. For claims from 2027 with an unknown network status, the officer must set it before paying.

In production we would also replay the open queue on both versions and compare before release. If the new version has a fault, the fix is a new release, and every affected claim can be found by its stored rule version.

## Data residency

**Requirement:** health data stays in India.

| Data | Production plan |
|---|---|
| Documents, database, backups | Starr's own network with Docker Compose, or a cloud region in India |
| OCR, rules, fraud checks | Same server as the app; no outside service |
| Language model | Off by default in the Docker install. Turn it on only with a model hosted in India under a contract that forbids training on the data |
| Core system | Existing Starr connection |
| Logs | Logs hold steps and errors, not documents. An error message can contain a value from a claim, so logs must stay in India too |

**The demo is not the production setup.** It holds only synthetic claims. Its server, database and files are in Mumbai, but its Gemini free tier does not guarantee processing in India and may use content to improve Google's products. It receives images of unclear pages, claim facts for clause explanations, and questions asked in the claim chat. This is acceptable for made-up data and would not be for real patients.
