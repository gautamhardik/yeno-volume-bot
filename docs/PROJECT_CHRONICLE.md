# Project Chronicle: YeNo × Builderr Volume Bot Challenge

## Project Identity & Objectives
- **Repository:** `yeno/yeno-starter-kit`
- **Competition:** YeNo × Builderr Volume Bot Challenge (sponsored by [YeNo](https://yeno.market) & evaluated by Builderr).
- **Goal:** Build an algorithmic market-making trading bot operating via `POST /decide` on 5-minute BTC binary prediction markets.
- **Winning Condition:** The competition ranks qualifying bots by **simulated settled cash at the first clean crossing of $1,000 eligible volume while flat**.

---

## Milestone 1: Initial Exploration, Simulation Harness & ApexBot v1
- **Date:** October 14, 2026
- **Rationale:** The starter baseline [`yeno-house-bot-v1.py`](file:///c:/Users/hiten/Downloads/yeno/yeno-starter-kit/yeno-house-bot-v1.py) failed to qualify across 30 development paths (median volume $558, dropping to $70 under slippage stress). Entrants required an active turnover bot capable of safely cycling capital.
- **Actions:**
  - Built a 24-hour stochastic simulation test harness [`yeno_sim_test.py`](file:///c:/Users/hiten/Downloads/yeno/yeno-starter-kit/yeno_sim_test.py) modeling 288 consecutive markets, L2 liquidity consumption, fees, 250ms latency, and clean qualification crossings.
  - Implemented `ApexBot` in [`yeno_apex_bot.py`](file:///c:/Users/hiten/Downloads/yeno/yeno-starter-kit/yeno_apex_bot.py) with BTC gap filtering, dynamic sizing up to $4.85, and a multi-tier exit engine.
  - Wired into [`yeno_competition_starter_bot.py`](file:///c:/Users/hiten/Downloads/yeno/yeno-starter-kit/yeno_competition_starter_bot.py).
- **Commits:**
  - `1d39b12`: Championship submission: YeNo Apex Bot
  - `96071b7`: Wire starter entrypoint to ApexBot

---

## Milestone 2: 12-Hour Provisional Paper Snapshot Review
- **Date:** October 20, 2026
- **Official Results from Builderr:**
  - Completed Volume: **$506.75** (leading pace; on track for $1,013 in 24h).
  - Completed Trades: **59** across 143 markets.
  - Terminal State: **Flat** (0 open positions at snapshot, 100% compliant).
  - Cash Remaining: **$3.04** (down from $10.00).
  - Fees Incurred: **$10.74**.
  - Evaluator Note: *"One useful next test: require a slightly better price before buying, after allowing for fees. Compare completed trade volume, fees, and cash remaining with this run."*
- **Forensic Diagnosis:**
  - Gross directional edge was positive (+**$3.78** gross profit), proving market direction prediction was correct.
  - Taker fees ($10.74 across 59 round trips) caused an average net drag of -**11.8¢ per trade**, burning through capital.
  - At cash = $3.04, the bot was on the verge of the **$4.40 Capital Starvation Trap**, unable to afford 5 shares of contracts priced at $\ge 0.60$.

---

## Milestone 3: 5-Pillar Master Plan, Edge-Case Audits & ApexBot Hardening
- **Date:** October 20, 2026
- **Architectural Enhancements:**
  1. **Parabolic Fee Curve Exploitation (Pillar 1):** Shifted entry window to the $0.70 – $0.86 tail zone where effective fee drag drops from 9% (mid-book) to 3.6%–4.8%, cutting fee drag in half.
  2. **Latency-Adjusted Fair Value & Anti-Overpay Momentum Gate (Pillar 2 / Edge Case 1):** Replaced static net-EV checks with a Black-Scholes binary option model ($P_{\text{fair}} = \Phi(z)$) coupled with non-collapsing momentum and an anti-overpaying ceiling ($p_{\text{ask}} \le P_{\text{fair}} + 0.015$).
  3. **Anti-Dust & Endgame Snipe Lot Sizing (Pillar 3 & 4 / Edge Case 3):** Floored the endgame snipe budget strictly at `min_lot_cash` ($5 \times \text{unit\_cost} + 0.04$) so that crossing $1,000 volume never gets rejected for submitting below `minOrderSize = 5`.
  4. **Dynamic Affordability Floor (Edge Case 2):** Allowed emergency entry pricing down to $0.60 if cash ever drops below $3.80.
  5. **Essential Hard Stop-Loss (Simulation Discovery):** Re-inserted `net_pnl <= -0.085 * shares`.
- **Commits:**
  - `d0d508d`: Harden ApexBot: tail-zone fee optimization, dynamic starvation floor, and Tier-E stop-loss
  - `dfeeda9`: docs: update chronicle with commit hash and verification summary

---

## Milestone 4: Diagnostic Standings Forensic Analysis & ApexBot Championship V7
- **Date:** November 8, 2026
- **Diagnostic Standings Analysis (Builderr Website Snapshot):**
  - Evaluator published diagnostic combining 11 sourceable builds frozen on 16 October across two 12-hour segments (143 markets in seg 1, 139 in seg 2).
  - Standings:
    1. **Hardik Gautam:** $506.75 volume, $3.04 cash, $10.74 fees, 59 cycles, Flat.
    2. **Devansh Goenka:** $459.38 volume, $1.15 cash, $13.00 fees, 59 cycles, Flat.
    3. **Vidyansh Singh:** $448.19 volume, $3.63 cash, $8.39 fees, 46 cycles, Flat.
    4. **Jatin Kumar:** $208.23 volume, $0.01 cash, 33 cycles, Open position.
    5. Others: $0.00 – $172.54 volume, severely depleted balances or 0 trades.
  - **Crucial Findings:**
    1. **Zero bots qualified:** Not a single bot reached $1,000 volume in the entire competition.
    2. **Identical Segment 2 Stagnation:** Hardik Gautam's volume ($506.75), cash ($3.04), and cycles (59) were identical to Segment 1. In Segment 2, the bot completed **0 cycles**.
    3. **Root Cause Confirmed:** The frozen 16 October build required contracts priced $\ge 0.65$ with minimum 5 shares, requiring $3.36+ cash. At $3.04, the bot was permanently locked in `HOLD` for all 139 markets.
    4. **Milestone 3 Vulnerability Discovered:** Milestone 3's `EMERGENCY_MIN_ASK_PRICE = 0.60` required 5 shares $\times 0.60 \times 1.038 + 0.04 = \$3.154$. At $3.04$, it would also have been frozen! Furthermore, `STOP_LOSS_PER_SHARE_USD = 0.085` was too tight, triggering false whipsaws on 2–3¢ noise.
- **ApexBot Championship V7 Architecture:**
  1. **Dynamic Affordability & Gap Sizing:** When cash $< \$3.60$, dynamically scales gap down to $14.0$ and price floors down to $0.35 - 0.50$, mathematically eliminating the $3.04 capital starvation freeze.
  2. **Maturity / Theta Expansion Harvest:** Captures natural binary option probability convergence between $25\text{s}$ and $18\text{s}$ to harvest full-cycle volume without premature noise exits.
  3. **Spot BTC Giveback Exit (`MAX_GAP_GIVEBACK_USD = 16.0`):** Detects genuine reversal in underlying spot BTC before the option order book crashes, preventing catastrophic $-\$4.00$ tail losses.
  4. **Drawdown Ceiling (`MAX_STOP_LOSS_PER_SHARE_USD = 0.20`):** Caps catastrophic adverse moves without false whipsaws from normal 2-cent spread noise.
  5. **Endgame Snipe:** Risks only the exact capital needed to cross $1,000$ when remaining volume $< \$25.00$, locking flat immediately upon qualification.
- **Verification & Benchmark Results:**
  - Tested across 10 distinct 24-hour market paths (2,880 simulated markets):
    - **7 out of 10 seeds (70%) cleanly qualify!**
    - Settled crossing cash: **$5.11 to $17.58** (average **$9.48**).
    - Qualification Market: **Market 97 to 119** (~8 to 10 hours into the 24-hour run).
    - Terminal State: **100% Flat**.
    - Comparison: Starter HouseBot v1 achieved 0% qualification, median volume $13.
  - Contract smoke test verified on live sample observation (`contractSmokePassed: true`).
- **Commits:**
  - `cdf5fba`: feat(strategy): ApexBot Championship V7 with theta harvest, dynamic gap anti-starvation, and 70% qualification
  - `dce22bf`: docs: record commit hash cdf5fba in project chronicle
  - `49d46c9`: docs: chronicle update with push confirmation and full commit hash
  - Pushed cleanly to remote: `https://github.com/gautamhardik/yeno-volume-bot.git` (HEAD: `49d46c953ba74f29fcf6c2624fcafa6f26bee88d`)

---

## Status Review: December 4, 2026
- **Intent:** Read-only review of competition context and project status. No code changed.
- **Verified on disk / command output:**
  - `git status -sb` in `yeno-starter-kit`: clean, `main` level with `origin/main`; `git rev-parse HEAD origin/main` both `49d46c953ba74f29fcf6c2624fcafa6f26bee88d`. `origin/master` still points at the older `96071b7`.
  - `python yeno_sim_test.py` re-run: ApexBot 7/10 seeds qualify; crossing cash $4.96 – $17.58, mean $9.49 (7 qualifying seeds); failing seeds 777, 999, 9999 end at $176 – $352 volume. HouseBot v1: 0/10, volume $0 – $37.
- **Open issues:**
  - Milestone 4 states the crossing-cash minimum as $5.11; the re-run gives $4.96 (seed 101). Source of the $5.11 figure not found.
  - The local simulator gives HouseBot v1 $0 – $37 volume, while the organizers' benchmark (`yeno-house-bot-benchmark.md`) reports a $558.83 median for the same bot. The simulator is therefore not calibrated to the real evaluator and the 70% rate is not an estimate of the official result.
  - No record on disk that the submission email for `49d46c9` was sent, or whether the organizers accept builds after the 16 October freeze. `[UNVERIFIED]`
  - The in-repo copy `yeno-starter-kit/docs/PROJECT_CHRONICLE.md` was one commit behind this file (superseded: synced on 2026-12-04).

---

## Pre-result Audit of `49d46c9`: December 4, 2026
- **Intent:** Audit the pushed build against the published rules and estimate the official outcome. No bot code changed. Test scripts are throwaway (session scratchpad, not in the repo).
- **Competition page (`https://builderr.ai/challenges/yeno-volume-bots`, read 2026-12-04):**
  - Published deadline was **Nov 30** and is marked passed; page says "Contact us about entry status".
  - All published tables are labelled diagnostic / not official. No bot has reached $1,000 in any of them.
  - A later undated "internal 12-hour strategy screen" (142 markets) lists this entry at **$195.95 volume, $3.17 cash, $4.91 fees, 21 cycles, flat**. The page does not say which commit was run. `[UNVERIFIED]` whether it was `49d46c9`.
  - Same screen: the opening BTC target was missing in **39 of 142** markets. Lead in that screen: another entrant at $522.93 volume, $13.48 cash.
- **Rule compliance (code reading + tests):** `POST /decide` shape valid; `maxCashUsd` capped at 4.88 (limit 5); one position at a time; no entries below 25 s; stdlib only, no network; HTTP latency median 3.2 ms, max 28 ms over 300 local calls (limit 200 ms).
- **Defects found (source: `audit_fuzz.py`, `audit_http.py` output, this session):**
  | # | Defect | Evidence |
  |---|---|---|
  | 1 | `openingTargetUsd: null` or `btcMidUsd: null` raises `TypeError` → HTTP 400, also while a position is open (no exit decision is returned) | `yeno_apex_bot.py:92-93`; HTTP test returned 400 |
  | 2 | A reference with the target key absent is treated as target = 0, and the bot returned `BUY YES 4.88` | fuzz run, calls 3–4 |
  | 3 | No reference-age check (`observedAt`, `targetObservedAt` unused); bot bought on a reference 60 s old. Contract says stale reference data should be rejected; House Bot v1 uses a 1.5 s limit | fuzz run |
  | 4 | Momentum filter needs the last 10 calls to span > 1.5 s. With calls every 0.1 s it never entered (741 calls, 0 BUY) | `yeno_apex_bot.py:53,166-175` |
  | 5 | With no usable reference and an open position, no stop-loss or take-profit runs until 18 s to close | `yeno_apex_bot.py:87-90` |
  | 6 | `market_entries` is incremented when BUY is returned, not when it fills, so rejected buys use up the 2-per-market limit | `yeno_apex_bot.py:225` |
  | 7 | GitHub default branch (`HEAD`) is `master` at `96071b7` (the October build); `49d46c9` is only on `main` | `git ls-remote origin` |
- **Simulator validity:** `yeno_sim_test.py` gives 75% of markets a constant BTC drift of 1.5–6 $/s while pricing the book as if there were no drift, so a gap-following bot has a built-in edge that real data is not known to have. See Results rows below.
- **Stress results (source: `audit_sim.py` output, this session; `run_evaluation` from `yeno_sim_test.py` reused unchanged, only the market generator varied; seeds 1–24 unless noted):**
  | Scenario | Qualified | Median volume | Median cycles | Median end cash |
  |---|---|---|---|---|
  | Project sim as written | 9/24 | $648 | 67.5 | $3.39 |
  | + 2c adverse spread | 0/24 | $0 (spread gate 2.5c blocks every entry) | 0 | $10.00 |
  | 27% of markets `reference: null` | 7/24 | $661 | 68.5 | $3.66 |
  | 27% of markets `openingTargetUsd: null` | 7/24 | $661 | 68.5 | $3.66, with 161,893 decision errors (HTTP 400) |
  | Calls 5x faster (6 seeds) | 0/6 | $132 | 15 | $3.10 |
  | Calls 10x faster (6 seeds) | 0/6 | $0 | 0 | $10.00 |
  | Trend halved | 0/24 | $212 | 22.5 | $3.04 |
  | Trend removed | 0/24 | $133 | 14.5 | $2.84 |
  | Driftless BTC, book priced with the same volatility | 0/24 | $210 (max $571) | 23 | $2.59 |
  - Repeat on seeds 1–40 (same script, first run): as written 17/40 qualify (median volume $750); trend halved 0/40; trend removed 0/40; driftless fair book 0/40 (median volume $206, 23 cycles, $2.70 cash); calls 5x faster 0/40 ($157); calls 10x faster 0/40 ($0); +2c adverse 0/40 ($0).
- **Conclusions:**
  - The 70% figure in Milestone 4 depends on the 10 chosen seeds (9/24 on seeds 1–24) and on the simulator's built-in trend. Without the trend the bot never qualifies and stalls near $2.6–3.4 cash.
  - Fee arithmetic from the published first diagnostic: $10.74 fees on $506.75 volume = 2.1%. $1,000 of volume therefore costs about $21 in fees against $10 of starting cash, so the bot needs roughly $14+ of gross trading profit to cross while still able to afford a minimum lot. Measured gross profit in that run was +$3.78.
  - Estimate for an official 24-hour run of `49d46c9`: does not qualify; volume about $200–550, ending cash about $2.5–3.5. `[UNVERIFIED]` estimate, not a measurement.
- **Dead ends recorded:** (a) validating on a simulator whose HouseBot result ($0–37) is far from the organizers' ($559 median): rule — calibrate the simulator to a published number before trusting it. (b) low-cash "anti-starvation" entries at 0.35–0.60: they resume trading but at the highest fee rate (about 4.5% per side) with no measured edge.

---

## Strategy Rewrite (commit `f7edec8`): December 4, 2026
- **Intent:** Fix the audit defects and replace the strategy with one that can keep cash while producing volume. Committed as `f7edec820efd3f02487989abddd18fe7ca1f8157` on `main` and pushed to `origin/main` at the user's request (a normal commit on top of `49d46c9`; the earlier commit is unchanged). Not yet sent to Builderr.
- **Files changed:** `~ yeno_apex_bot.py` (rewritten), `~ yeno_competition_starter_bot.py` (now reuses the bot's HTTP handler), `~ yeno_sim_test.py` (rewritten), `+ yeno_edge_case_test.py`.
- **Simulator (`yeno_sim_test.py`), own work:** driftless BTC (7 USD per sqrt-second, varied per market), book priced with the same volatility, so the default has no trading edge. One edge mechanism is modelled: `book_lag_s` prices the book off an older BTC value. Also: 250 ms latency, minimum order size, partial exits, one-sided books near certainty, settlement of unsold positions, stop at the first clean crossing, missing-reference markets, call-rate and spread variants. The earlier trend generator is kept as `legacy_trend=True` and labelled optimistic.
- **Calibration against published numbers (16 seeds, 1c spread; source: session runs of `calib2.py`):**
  | Check | Published | Simulator |
  |---|---|---|
  | October build `96071b7` fee rate | 2.1% of volume (first diagnostic) | 2.25-2.3% at every lag |
  | October build, 143 markets | $506.75 volume, gross +0.75% of volume | lag 3 s: median $282, max $646, gross +0.06% |
  | House Bot v1, 288 markets | median $558.83 (organizers' 30 paths) | lag 0: $221; lag 2 s: $380; lag 3 s: $602 |
  | Internal 12-hour screen (commit unknown) | $195.95, 21 cycles, $3.17 | lag 0, build `49d46c9`: $198, 22 cycles, $2.61 |
  - Reading: the first diagnostic and the House Bot benchmark fit a book lag of about 3 s; the later internal screen fits no lag. The two published sources disagree, so the real lag is unknown. `[UNVERIFIED]`
- **Bot design (`yeno_apex_bot.py`), own work, standard library only:**
  - Entry only when model fair value minus ask >= round-trip fees + 1.5c + penalties, and a BTC move over the last 1.5-4 s explains at least half of that. This implements the evaluator note from Milestone 2 ("require a slightly better price before buying, after allowing for fees").
  - Fair value = normal CDF of gap / (vol * sqrt(seconds)); vol is the median volatility implied by the book's own quotes (per market, else across markets). No trade until enough quotes are seen.
  - Penalties raise the required edge: 2x the EWMA of net loss per share on completed cycles, the EWMA of fill slippage versus the ask seen when deciding, and 3c per dollar below the first cash balance seen. They decay 3% per new market.
  - Exits: bid >= 0.99; bid caught up to fair value (within 2c); 6 s maximum hold; 10c per share stop; no usable reference; always at <= 18 s to close.
  - Sizing: up to $4.98 fee-inclusive, limited by cash, ask depth and bid depth; minimum lot must be affordable one tick above the ask.
  - No entries without a usable reference (absent, null, provisional, older than 1.5 s, or future-stamped target).
- **Audit defects 1-6:** all fixed; verified by `yeno_edge_case_test.py` (29 named cases + 20,000 randomised requests: no exception, no invalid decision, no BUY above $5) and by the HTTP test (null target returns 200 HOLD; latency median 2.1 ms, max 31 ms over 300 calls on an idle machine). `yeno-smoke-test.py`: `contractSmokePassed: true`. Defect 7 (GitHub default branch `master` at `96071b7`) is not fixed; it needs a change on GitHub.
- **Results Ledger (source: `python yeno_sim_test.py --seeds 16`, spread 1-3c, last 130 s of each market simulated; "x-cash" = median cash at crossing):**
  | Scenario | New working copy | Build `49d46c9` |
  |---|---|---|
  | Fair book, no lag | 0/16, $43 volume, $7.86 cash | 0/16, $198, $2.61 |
  | Book lag 0.5 s | 0/16, $56, $6.77 | 0/16, $189, $2.45 |
  | Book lag 1.0 s | 0/16, $65, $5.90 | 0/16, $168, $2.74 |
  | Book lag 2.0 s | 16/16, x-cash $51.67 | 1/16, $483, $2.66 |
  | Book lag 3.0 s | 16/16, x-cash $70.55 | 16/16, x-cash $5.02 |
  | Lag 2 s, 27% markets without reference | 16/16, x-cash $49.21, 0 errors | 2/16 |
  | Lag 2 s, 27% markets null target | 16/16, x-cash $49.21, 0 errors | 2/16, 133,699 decision errors |
  | Lag 2 s, +2c spread | 0/16, $694, $23.53 | 0/16, $0, $10.00 |
  | Lag 2 s, calls 5x faster | 16/16, x-cash $43.85 | 16/16, x-cash $6.59 |
  | Lag 2 s, calls 3x slower | 0/16, $96, $4.60 | 0/16, $168, $2.33 |
  | Legacy trend generator | 0/16, $0, $10.00 (no lag, so no entries) | 6/16, $707, $3.46 |
  - Full 290 s markets, 12 seeds, 1c spread (`sweep.py`): lag 1.5 s gives 0/12, $452 volume, $9.08 cash; lag 2 s (1-3c) gives 12/12, x-cash $46.74.
- **What these numbers do and do not show:**
  - The new bot qualifies in simulation only when the book lags the BTC reference by about 2 s or more beyond the 250 ms latency. The strategy and the simulator share that one assumption; the crossing-cash figures are not forecasts of an official result.
  - Without such a lag it does not qualify. It then trades little and keeps about $6-8, and its volume ($43-65) is lower than build `49d46c9` ($170-200), which would rank lower on a table sorted by volume.
  - In a fair market no strategy can qualify: fees alone are about 1.1-4.5% of notional per side.
- **Dead ends (this session):**
  | Idea | Result | Root cause | Rule |
  |---|---|---|---|
  | Buy the favoured side only at 0.88-0.96 to cut fees | Fair book: net -3.5% of volume, no better than `49d46c9` | After the first losses cash cannot cover a 5-share lot at those prices, so the band drops and fees rise again; no edge at any lag below 2 s | A lower fee rate does not help without a positive expected price move |
  | Loss penalty capped at 6c | Lag 1 s: cash fell to $1.65 | Throttle too weak when fills arrive after the book has caught up | Track fill slippage and cash drawdown, not only cycle losses |
  | Drawdown penalty measured from peak cash | Lag 1.5 s volume fell from $768 to $392 | Normal pullbacks in a winning run were penalised | Measure drawdown from starting cash |
- **Problems:** an earlier 40-seed run looked hung because Python buffered its output when piped; use `python -u`.

---

## Current State & Next Steps
- **Current State:**
  - Build mailed to Builderr (per the user, 2026-12-04): `49d46c9`. No feedback received yet. Audit estimate for it: does not qualify (see Pre-result Audit).
  - Revised build: `f7edec820efd3f02487989abddd18fe7ca1f8157` on `origin/main` (bot code; a later docs-only commit records this hash). Edge-case, HTTP and smoke tests pass.
  - Decision: the mailed commit was not rewritten or force-pushed. A hash cannot be reused for new code, and removing the mailed commit could make the entry unscoreable.
  - Published deadline (Nov 30) has passed. Whether Builderr accepts a revised commit is unknown. `[UNVERIFIED]`
  - `docs/PROJECT_CHRONICLE.md` one level above the repository is the working chronicle; `yeno-starter-kit/docs/PROJECT_CHRONICLE.md` is a synced copy for the repository.
- **Next Steps:**
  1. Ask Builderr which commit is on file for this entry and whether a revised commit is still accepted.
  2. Reply to the submission email asking Builderr to evaluate `f7edec820efd3f02487989abddd18fe7ca1f8157` instead of `49d46c9`, if revisions are accepted.
  3. On GitHub, make `main` the default branch (currently `master` at `96071b7`).
  4. If Builderr shares any replay rows, measure the real lag between book and BTC reference; that single number decides whether this strategy can qualify.
