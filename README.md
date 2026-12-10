# MovingCompanyReview — GenLayer Intelligent Contract

Moving-company damage/loss claim review by GenLayer consensus. A customer
who hired a moving company wants to know whether their damage or loss claim
is justified before pressing the mover for compensation. Anyone registers a
claim with the mover company name, the move date, the list of damaged or
lost items with declared values, the claim amount (whole USD), and the
evidence text or URL (photos, inventory list, condition report). Anyone
triggers a review. The leader fetches the evidence (stored text, plus the
linked page when a URL is given) and an LLM reviews the claim, returning
strict JSON with a verdict (`approved` / `partial` / `denied`), scores 0-100
for damage-evidence strength, mover liability and compensation fairness, and
a short rationale; the total is the deterministic sum of the three scores
(0-300). Every validator independently re-fetches the same evidence and
re-runs the review; consensus accepts only when the verdict matches exactly
**and** the total scores agree within ±10 points, so no single leader can set
a verdict alone. The owner can close a claim; the submitter can withdraw
their own open claim. No money moves in this contract — no GEN transfers,
no payments.

## Deployed on StudioNet

- **Contract address:** `0x7793393f971149889FCCA86a0BFEd61137120dec`
- **Deploy tx hash:** `0x8675f8d363caa7adc9d6c81bf89ec241a2eb01818b05ce7a3f96d04ac44b74a4`
- **Consensus:** ACCEPTED
- **Deployer:** `genlayer-builder` (`0x964a26eae6b98b0b14de7e42175110f50d6e5559`)
- **Deployed:** 2026-12-10 (GenLayer StudioNet, runner
  `py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0`)

## Live consensus proof (2026-12-10)

Claim `move-live-001` (Dhaka Safe Movers, move Dhaka to Satkhira on
2026-12-05 — 55-inch Samsung TV, declared $600, screen cracked; wooden
dining table, declared $350, deep scratches; claim $950) was registered and
reviewed on-chain:

- Register tx
  (`0x28901445b9cf5e8cfc2f02456ce15754bac532834642e1b7c7583586f736836b`)
  — consensus ACCEPTED.
- Review tx
  (`0x4359954b3b285a19cd0c4058b6e3cd3b4611ce453a874bc93bbfb6b12ae94598`)
  — consensus ACCEPTED on the first attempt: **verdict `approved`, total 260 /
  300** (damage evidence 90, mover liability 90, compensation fairness 80),
  stored on-chain with the leader's rationale ("Delivery photos document
  both types of damage, and the reported flat carrying of the TV and dragging
  of the table support mover liability. The $950 claim matches the combined
  declared values, though no replacement quote or repair estimate establishes
  that the table requires its full $350 value in repairs.").

## How it works

- `register_claim(...)` — register a damage/loss claim with 7 fields
  (claim id, mover company, move date, items list with declared values,
  claim amount in whole USD, evidence text, evidence URL).
- `review_claim(claim_id)` — run the consensus review; stores the verdict,
  the three scores, the total and the rationale, and marks the claim
  `reviewed`.
- `close_claim(claim_id)` — owner only; closes a claim so it can no longer
  be reviewed.
- `withdraw_claim(claim_id)` — submitter only, while the claim is still
  open (`pending`).
- `get_claim(claim_id)` / `get_claim_count()` / `get_claim_ids()` — read
  methods.

## Validation

- genvm-lint: AST checks 3/3 passed. Validation reports E101 on the runner
  (known false failure: genvm-lint 0.11.0 expects a `.tar` runner bundle,
  GenVM v0.6 runners are `.zip`).
- Direct tests: 9/9 passing (`pytest tests/direct/`).
- GLSim integration tests: 5/5 passing (`gltest tests/integration/`),
  including a full-consensus review. Note: a fresh install of
  genlayer-test[sim]==0.30.2 needs the calldata patch applied to the
  installed glsim package (`cd.get("method") or cd.get("")` in
  `glsim/engine.py` and `glsim/server.py`) — v0.6 calldata puts the method
  name under the `""` key.

## Project layout

- `contracts/movingcompanyreview.py` — the Intelligent Contract
- `tests/direct/` — fast direct-mode tests (mocked LLM)
- `tests/integration/` — GLSim full-consensus tests
- `live_review.cjs` — live on-chain register/review driver (StudioNet)
- `deploy-result.json` / `live-review-result.json` — deploy and live-review
  receipts
