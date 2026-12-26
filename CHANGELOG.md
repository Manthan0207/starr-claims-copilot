# Changelog

## Unrelated files, pages and a new look

**Shipped:** 26 December 2026.

- **Fixed:** a restaurant or electricity bill sent with a real discharge summary was approved. A bill must now show the hospital stay
- **Fixed:** an unrelated page with another person's name raised a name mismatch flag
- The queue, audit log and accuracy cases are split into pages
- New login page, side menu and layout
- The claim page shows each step while the files are being read
- **Fixed:** a question typed in **Ask** was lost when another tab was opened
- **Fixed:** a file dropped beside the upload box made the browser leave the form
- **Fixed:** the previous page image stayed on the screen until the next one was loaded
- **Fixed:** the test hook returned a decided claim to anyone who knew its number. The policy number must now match too
- Files that are not a PDF or a photo are refused before the upload

## Missing documents and streamed answers

**Shipped:** 26 December 2026.

- Files can be added to a claim after it was submitted
- A claim without a hospital bill says so, and asks for the bill
- A claim without a discharge summary is no longer approved. It goes to `query`
- A missing ID card or prescription is shown as a note
- Chat answers appear while they are being written, and use the reason for the decision

## 2027.1 rules: day-care claims and non-network co-pay

**Shipped:** 26 December 2026. **Applies to:** admissions on or after 1 January 2027.

### What changed

- **Day-care claim type.** A claim is day-care when the discharge summary says "day care" or "day-care", or when admission and discharge are on the same date. The room limit and its proportionate cut do not apply. Non-payable items, waiting periods, the cataract sub-limit and co-pay still do.
- **Non-network co-pay.** A hospital outside the network adds a 15% co-pay after all other deductions. It is added to any age or plan co-pay, and the total is never above 30%.
- **Test hook.** The result now includes `claim_type`: `inpatient` or `daycare`. Nothing else changed.
- **Workbench.** The claim type is shown on the claim and in the decision reason. The hospital's network status comes from the claim, or from what an officer set earlier for that hospital. When it is unknown, the officer must set it before paying a 2027 claim.
- **Tests and evaluations.** Added unit tests, including the 31 December and 1 January cut-off, and 14 new evaluation cases.

### Why

Starr Health approved both changes for its new policy year. Day-care treatment has no room stay, so a room limit makes no sense for it. The co-pay encourages members to use network hospitals.

### Effect on claims already in the queue

None. The rule version is chosen by admission date, not by processing date. All 20 known claims give the same result with the old rules alone and with both versions in place.

The project was started after this request arrived, so both versions were built together. The "before" numbers in the README come from running the new cases with the `2026.1` rules.

## First version

**Shipped:** 26 December 2026.

- Document reading with OCR, page classification and source positions
- Rules engine `2026.1` with a reason and clause for every line
- Fraud checks, officer workbench, SOAP core adapter, audit log, metrics and evaluations
- Claim chat, Hindi page reading and Docker Compose files
