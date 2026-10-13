# Paper outline: Gemma 4 Developer Agent, paper track

**Status: structure, design and findings only. The prose is deliberately not
written here.** The host has said purely LLM-written text scores badly
("slop will not score well"), so every paragraph of the submission should be
written by Subomi from these bullets. Numbers come from
`docs/paper/RESULTS.md`, which `research/analyze.py` generates; do not copy a
number from anywhere else.

Rules checked on 13 Oct 2026 (Kaggle pages and host forum replies, via the
Kaggle API): due **12 Nov 2026 23:59 UTC**; at most 3,000 words; required
sections are title and subtitle, abstract, introduction, methods and
experiments, related work and citations; five criteria scored 0 to 5 and
averaged (Novelty, Quality = generality beyond the competition, Relevance to
software engineering and agentic learning, Verifiability, Clarity); arXiv
posting is explicitly fine; ties go to the paper "entered first", so submit a
complete version early and edit after; winners license Apache 2.0. The 31B
checkpoint is required for the leaderboard track, not for papers.

## Working title

*Green is not a test: how often a small model's passing tests catch nothing,
and turning mutation survivors into a verifiable reward*

(Alternatives: "Surviving mutants as free, verifiable tasks for test-writing
agents"; "Run, not read: differential verification of LLM-written tests".)

## The question

Coding agents validate their own tests by running them: a test that passes is
taken as a test that works. SWE-style agents do the same when they "reproduce
the bug with a failing test". **How often is that wrong, for a small open model
on commodity hardware, and what does it take to make it right?**

Concretely, with Gemma 4 E2B (4-bit, llama.cpp, CPU only):

- **RQ1, capability.** Given a surviving mutant in a real library, how often
  does the model produce a test proven to kill it (passes on the original and
  fails on the mutant, twice each, in fresh copies)? With one draft, and with
  up to three drafts and execution feedback.
- **RQ2, theatre.** Of the model's tests that pass on correct code, what share
  also pass on the mutant they were written to catch? That share is exactly
  what a "run it, it is green" acceptance check would wrongly accept.
- **RQ3, failure anatomy.** Where do drafts fail: rejected statically (reading
  source), cannot run (imports, API misuse), wrong oracle (asserts the wrong
  expected value), or non-discriminating input? By mutant kind and library.
- **RQ4, context.** Does showing the model how existing tests call the code
  change the outcome? (Ablation `nocontext`.)

## Why it matters (Relevance, Quality)

- The verification contract turns every surviving mutant into a task with a
  machine-checkable success criterion and no human label. Survivors are
  unlimited, cheap to generate on any repository with a suite, and come with a
  known fault. That is a **reward signal for test-writing agents** (rejection
  sampling, RL), and a **benchmark that cannot leak**, because new survivors
  can be generated on code written after any training cut-off.
- RQ2 quantifies a failure mode every agent framework that "runs the tests"
  has: green is not evidence that a test tests anything.
- It runs on a CPU with a 2B-class model, so the method is available to
  anyone, and the measurements bound what a small local model can be trusted
  with.

## Method (Verifiability)

- **Targets.** Four pure-Python libraries with their own unmodified suites,
  pinned commits in `research/repos.json`: python-slugify, semver, tabulate,
  inflection.
- **Mutants.** Deterministic AST operators (comparison boundaries, negations,
  arithmetic, boolean operators, constants, dropped return values), docstrings
  and type annotations excluded. Each mutant runs the suite in a fresh copy;
  every apparent survivor is re-run twice and dropped if its verdict moves
  (`confirm=2`). Flaky count reported per library.
- **Sample.** 8 survivors per library (32 in all), fixed seed 2026, stratified
  round-robin over mutant kinds so constants (the most numerous and most often
  equivalent) do not dominate. (12 per library was planned; CPU throughput on a
  shared machine forced 8.)
- **Agent.** One conversation per (mutant, seed). The prompt opens with the
  task ("write ONE new unit test... not a rewrite of the function"), then the
  function, the unified diff of the mutation (operator mutants diffed against
  the unparsed original so only the mutation shows), the context for the
  condition (`full`: an excerpt of existing tests that call the module;
  `graph`: the source of up to two functions in the library that call the
  mutated one, i.e. its one-hop in-neighbours in an AST call graph;
  `nocontext`: neither), the rules, and a skeleton with the import already
  written. The assistant turn is prefilled with that import and `def test_`.
  Temperature 0.2, seeds 0, 1, 2 passed to the server, max 1,000 new tokens,
  up to 3 drafts.
- **Pilots (excluded from all results, logs kept in `results-pilot*/`).** 16
  episodes on python-slugify across three pilots, 1 repair. They showed the
  harness, not the model, failing first: the model returned the function
  instead of a test, called it without importing it, or reasoned in comments
  until truncated. Each pilot led to one change (task-first prompt and
  skeleton with automatic import; assistant prefill; a "cut off mid-reasoning"
  verdict with specific feedback). Report this; it is a finding about how
  small models must be driven, and hiding it would cost Verifiability.
- **Verifier.** Static vet (rejects `open`, `inspect`, `__file__`, `exec`,
  etc.), then run on original x2, then on mutant x2, each in a fresh copy,
  60 s timeout; a hang on the mutant is not accepted. Feedback after a failed
  draft quotes the failing output. Draft outcomes: truncated (cut off while
  reasoning in comments), rejected (static), could not run, wrong about the
  code (fails on original), passes but catches nothing (passes on mutant),
  proven.
- **Conditions run, in priority order** (resumable, libraries interleaved so a
  partial run covers all four): `full` seed 0, `nocontext` seed 0, `graph`
  seed 0, `full` seeds 1 and 2. RESULTS.md states how many episodes of each
  actually completed.
- **Statistics.** Cluster bootstrap over mutants (2,000 resamples, seeds kept
  together) for 95% CIs; per-seed rates reported to show sampling variance.
  "Killable" = killed by any draft in any run, a lower bound on non-equivalent
  mutants; repair rate is also reported on that subset.
- **Hardware and cost.** One shared 24-core x86 box, no GPU; llama.cpp build
  11583, 10 threads, 2 parallel slots, Gemma 4 E2B QAT Q4_0 GGUF from
  `google/gemma-4-E2B-it-qat-q4_0-gguf` (sha256 fa401b55...). Report median
  seconds and tokens per episode from `RESULTS.md`.
- **Reproduce.** `research/harness.py prepare | mutate | sample | repair |
  analyze`; every draft, its verdict and its output are in
  `results/*.jsonl`. Publish the jsonl as a Kaggle dataset alongside the
  notebook.

## Findings (fill from RESULTS.md, one bullet each)

- F1 (RQ1): repaired rate with feedback, all libraries, with CI. Compare to
  first-draft rate. The gap is what execution feedback buys.
- F2 (RQ2): theatre rate, and weak-check false-accept rate. Headline sentence
  candidate: "X% of the tests Gemma wrote that passed on correct code would not
  have caught the bug they were written for."
- F3 (RQ3): dominant failure is ... (from the by-attempt table). Which mutant
  kinds are hardest.
- F4 (RQ4): context ablation effect, with CI; say plainly if it is not
  significant.
- F5: per-seed spread (sampling variance) versus between-library spread.
- F6: the engineering result that makes the measurement trustworthy: reused
  working copies produce wrong verdicts in both directions because CPython
  trusts a `.pyc` whose source changed within mtime granularity
  (`docs/ENGINEERING.md`). Any agent harness that reuses a checkout between
  candidate patches is exposed to the same bug.

## Figures

- Fig 1 `fig1_repair_rate.png`: first draft vs with feedback, per library, CIs.
- Fig 2 `fig2_draft_outcomes.png`: what each draft did, by attempt number.
- Fig 3 `fig3_context_ablation.png`: full vs no context (if run).
- Table 1: mutation runs per library (score, survivors, flaky, wall time).
- Table 2: repair metrics per library with CIs.

## Related work (to cite, verified 13 Oct 2026)

- Foster et al., *Mutation-Guided LLM-based Test Generation at Meta* (ACH),
  arXiv 2501.12862, 2025. LLM mutants + LLM tests at Meta; 73% of tests
  accepted in Messenger/WhatsApp test-a-thons; equivalence detector precision
  0.79 / recall 0.47 raw (0.95 / 0.96 with pre-processing); Llama 3.1 70B.
  **Position:** we study the opposite end of the scale (2B model, CPU), measure
  how often passing tests are vacuous, and make no LLM equivalence judgement.
- Becker, ..., Harman et al., *Just-in-Time Catching Test Generation at Meta*,
  arXiv 2601.22832, 2026; Harman, O'Hearn, Sengupta, *Harden and Catch*,
  arXiv 2504.16472, 2025 (definitions of hardening vs catching tests).
- Tip, Bell, Schäfer, *LLMorpheus*, arXiv 2404.09952: LLM mutants in
  JavaScript; 20% of surviving LLM mutants equivalent vs 1% for StrykerJS.
- Wang et al., *A Comprehensive Study on LLMs for Mutation Testing*, arXiv
  2406.09843 (cite a specific version; numbers changed between v1 and v5).
- Dakhel et al., *MuTAP*, arXiv 2308.16557: surviving mutants in the prompt
  to improve LLM test generation (Codex, Llama 2).
- Tian et al., *LLMs for Equivalent Mutant Detection*, ISSTA 2024, arXiv
  2408.01760.
- Kiele et al., *Test-Aware Mutant Generation Using LLMs*, ESEM 2026, arXiv
  2609.35841: mutants that pass base tests; mutmut 4.4% / 5.7% verified-fault.
- Chang et al., *AdverTest*, arXiv 2602.08146; Sun et al., *SWE-Mutation*,
  arXiv 2605.22175 (repo-level, agentic mutants cut detection 71% to 40%).
- Classic: DeMillo, Lipton, Sayward 1978; Jia and Harman survey 2011 (add).

## Threats to validity (write honestly)

- Python only, four small libraries, 32 survivors; generality claims must stay
  modest. Mitigation: method is language-agnostic, harness is one command.
- Survivors sampled from operator mutants only; model-written mutants not
  studied here.
- Equivalence unknown per mutant; repair rate is a lower bound on capability.
- One model size; no thinking mode; temperature fixed.
- Repair prompts show the mutation diff, which a real bug report would not;
  this measures "catch a known fault", the hardening setting of Harman et al.

## Which prize to aim at

A writeup can be considered for several awards but win only one. Two fit:

- **Best Paper** if the findings are sharp (RQ2 especially).
- **Best New Resource** ($10k): the logged episodes are a dataset nobody has:
  real-library surviving mutants, each with every draft a small model wrote,
  executed on the original and the mutant, labelled proven / passes but
  catches nothing / wrong oracle / cannot run / cut off. Plus the harness that
  makes more of it from any repository with a suite. If the numbers are
  modest, lead with the resource.

## What is not done yet (for Subomi)

- The prose. All of it.
- Optional, if time: a second model (Gemma 4 E4B or 12B via an API) for the
  generality criterion; a `graph` condition using the competition's provided
  code graphs (callers of the mutated function as context) to reach the
  graph-ML judges and the Best New Application prize; the thinking-on ablation.
