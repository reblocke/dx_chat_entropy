# How does a model combine diagnostic findings?

Estimate the change in a finding’s likelihood ratio (LR) when other findings are already known.
Then compare the model’s full differential with the distribution implied by naïve Bayes.
The only observations are elicited model probabilities. There are no patient outcomes,
reference LRs, calibration estimates or student scores.

## Run the workflow

Run from the repository root. The first three commands require no API key.

```bash
uv run --locked --group compound pytest -q tests/test_compound*.py
uv run --locked --group compound python scripts/run_compound_pilot.py manifest
uv run --locked --group compound python scripts/run_compound_pilot.py smoke
```

Inspect `artifacts/compound_features/prompts.jsonl` and
`artifacts/compound_features/synthetic/smoke/report.md`. Synthetic data exercise the code.
Their effects and repeat variability are invented.

For a live run, export `OPENAI_API_KEY` and set `DX_MODEL_ID` to the chosen model ID.
Use one version that supports Chat Completions with JSON object output. Prefer a pinned
snapshot. The CLI reads environment variables directly. Keep credentials out of logs.
The example permits 510 planned calls and up to 10 additional attempts for this run.
The cap counts requests, not tokens or dollars.

```bash
CONFIRM_PAID_RUN=1 uv run --locked --group compound python scripts/run_compound_pilot.py run \
  --model "${DX_MODEL_ID:?Set a model ID}" --run-id pilot-v1 --repeats 5 --max-calls 520
```

Repeat the same command to resume. Use one writer per run directory. Keep the run ID, seed,
model, manifest and block count fixed. The limit applies across restarts within this directory.
Changing the directory starts a new budget. An interrupted reservation counts toward the cap.
The runner stops on provider errors, ledger inconsistencies or a change of resolved model.
Review the cause before resuming. Never edit the ledger to bypass the cap.

After collection, the runner writes the report automatically. Rebuild it offline with

```bash
uv run --locked --group compound python scripts/run_compound_pilot.py report \
  --run-dir "artifacts/compound_features/${DX_MODEL_ID}/pilot-v1"
```

Keep the whole run directory local. It contains raw replies, timestamps, usage when
available, the response ledger, run settings, prompts and derived results. Retain the Git
revision with the analysis. Do not commit generated files.

## Prompts and cases

[The case configuration](../config/compound_features.yaml) specifies the wording,
diagnosis categories, source rows, workbook checksums and nominated diagnosis pairs.
[The registry](../config/lr_differential_scenarios.yaml) supplies workbook paths and sheets.
The script checks both the workbooks and the generated manifest before collection.
Only prompt text and, for serial follow-ups, the preceding conversation reach the model.
Omission means unknown. Each vector allocates one primary cause among the listed categories.

| Case | Varying findings in order | Nominated odds | Subsets |
| --- | --- | --- | ---: |
| Carter | Exertional worsening, sweating, dyspnea, nonpleuritic pain, pain not reproduced by palpation | Ischemic cardiac / musculoskeletal | 32 |
| Torres | Polyuria, polydipsia, nocturia, toe tingling, reduced vibration sensation | Diabetes / vascular disease excluding type 2 diabetes | 32 |
| Sperle | Unintentional loss, four months, five pounds, unchanged diet | Malignant uterine mass / perimenopause | 16 |

Sperle’s 16 states all include weight loss. A separate bare stem measures its effect.
Size counts varying findings. A complete block contains 80 grid prompts, one bare stem,
six Carter semantic controls, three reversed joint prompts and six two-turn conversations.
Shuffle the 96 independent conversations in each block. Only the six follow-ups use history.
The default seed fixes the schedule and the synthetic fixture. It does not seed the provider.

## Analysis

For Carter, use the four independent conversations `grid-C-0`, `grid-C-1`, `grid-C-2`
and `grid-C-12`. Let O be ischemic cardiac probability divided by musculoskeletal probability.
Sweating alone has implied LR O(2)/O(0). After exertional worsening it has implied LR
O(12)/O(1). For example, odds of 0.5, 2, 1.5 and 3 give LRs of 3 and 1.5.
The ratio is 0.5 and the log₂ difference is −1.

For each case let z be log₂ of the nominated odds. For a final set F containing finding f,
calculate the following within each block, using 0 for the case baseline.

```text
marginal(f)       = z(f) − z(0)
conditional(f,F)  = z(F) − z(F without f)
r(f,F)            = conditional(f,F) − marginal(f)
D(F)              = z(F) − z(0) − sum[marginal(f) for f in F]
```

Under naïve Bayes both gaps are zero. D includes lower-order interactions.
The two directions of a pair have the same r by algebra. Keep both for directional
interpretation and count the pair once in the primary summary. The 63 sets of size 2–5
yield 178 directed additions and 152 primary comparisons per block. Shared baselines
and subsets make these comparisons dependent.

Reconstruct the naïve Bayes differential by computing a weight for each diagnosis k in
log space and normalizing across diagnoses. The baseline enters once.

```text
log w(k,F) = log p(k,0) + sum[log p(k,f) − log p(k,0) for f in F]
p_NB(k,F)  = w(k,F) / sum_j w(j,F)
```

Use independently elicited two-turn conversations for the first pair in each case.
Chaining ratios from the same grid always recovers the joint odds. Compare serial and joint
endpoints in matching orders, then reverse each presentation separately. In Carter, examine
HTN versus hypertension and the addition of location after substernal pressure. Adding
pressure quality after location supplies new information. Keep these controls separate.

## Read the results

| Files | Unit and measures |
| --- | --- |
| `report.md` | Run quality, worked pairs, primary and impact summaries, links to all plots |
| `quality.csv`, `probabilities.csv` | Planned prompt status and each validated diagnosis probability by block |
| `edges_by_block.csv`, `edges.csv` | Directed additions, signed log₂ LR increments, gap r, repeat SD, counts and direction changes |
| `primary.csv` | Case and size, planned and complete comparisons, signed median, median absolute gap, quartiles, range, typical fold ratio, fraction ≥2-fold apart and repeat variability |
| `posteriors.csv` | Baseline, joint and naïve probabilities and percentage-point gaps by diagnosis, set and block |
| `sets_by_block.csv`, `sets.csv`, `impact.csv` | Full-set departure D, total variation, target probability, changes in top diagnosis, entropy reduction and KL divergence |
| `controls_by_block.csv`, `controls.csv` | Order, serial versus joint, semantic controls and the separate weight-loss comparison |

Average signed r across blocks before taking its magnitude. Summarize by case and size.
Each set receives equal weight within a size and each eligible final finding receives equal
weight within a set. The typical fold gap is 2 raised to the median absolute mean r.
A magnitude of 1 is a twofold difference. It is a descriptive threshold.
The sensitivity statistic `adjusted_ms` averages mean(r)² − sample variance(r)/R over
complete contrasts for R independent blocks with stable means. Retain negative estimates.

Total variation is half the sum of absolute probability differences. Other gaps use joint
minus naïve Bayes. Entropy reduction is H(baseline) − H(p), and KL is KL(p || baseline),
both in bits. Compute these before averaging blocks. Exclude ties from top-rank comparisons.
The switch summary averages within-set fractions across rankable sets. Three selected cases
and five repeat blocks support descriptive comparisons. The reported spread does not measure
population uncertainty.

The runner requires exact category IDs, finite probabilities in [0,1] and an absolute sum
error ≤0.001 before normalization. It allows one retry for invalid output. An invalid first
turn after both attempts blocks its follow-up. Preserve zeros. Undefined log odds and
unavailable metrics remain missing. A zero baseline class precludes full naïve Bayes
reconstruction. The primary summary requires every eligible contrast in a set across all
blocks. Secondary metrics use available blocks with their own denominators.

Each figure is saved as a vector PDF and a 320 dpi PNG.

1. `fig1_conditional_lr` shows signed and absolute log₂ LR gaps by case and size.
2. `fig2_posterior` shows total variation and differences in entropy reduction and KL.
3. `fig3_presentation` shows matched presentation, order and semantic controls by block.
