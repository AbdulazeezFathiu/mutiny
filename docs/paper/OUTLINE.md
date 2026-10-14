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
checkpoint is required for the leaderboard track, not for papers. Joining
requires **identity verification** (`requiresIdentityVerification: true`),
which can take days: join early.

## Reframing after the audit (13 Oct 2026; bullets, not prose)

- Lead claim: **verifier reliability for test-writing agents: green is not
  tested.** The agent's own acceptance check ("the new test passes") is the
  object of study; the mutant gives it a ground truth.
- Do not lead with the pooled "88%"; lead with the audited rate. The
  equivalence audit (F5) found only 6 of 32 survivors equivalent, so the
  pooled number was not mostly an equivalence artefact, as feared. On the 26
  non-equivalent survivors, 86% [72%, 97%] of green drafts caught nothing; on
  the 16 catchable in the default configuration through ordinary calls,
  73% [48%, 92%]. The killable-only 27% is chosen by outcome (the five
  survivors the model could handle) and must not be the headline either.
- Feedback claim: weaken to "execution feedback raised yield from 4% to 12%"
  until a **placebo-feedback** control exists (2608.19626 shows feedback gains
  can vanish against a density-matched placebo). The placebo condition is
  planned in a separate run (kill list #20); not run yet.
- Novelty is narrow: a 2B model on CPU, real-library survivors, an executed
  verdict per draft, a released dataset. Iterative LLM mutant-killing in
  Python is not new (2503.08182; MutGen 2506.02954). Say so.
- Target **Best New Resource**: the labelled mutant x draft x verdict dataset
  plus the harness that makes more of it, with the equivalence labels from F5.
  Best Paper only if the placebo control and a second model land.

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

## Findings (from RESULTS.md, 13 Oct 2026; 157 episodes, 453 drafts)

Numbers are for Gemma 4 E2B QAT Q4_0 on CPU; CIs are 95% cluster bootstrap
over the 32 survivors. Write the prose around these; do not round them up.

- **F1 (RQ1, capability).** With execution feedback (up to 3 drafts), 12%
  [3%, 22%] of survivors got a proven killing test (condition full, 3 seeds:
  16%, 9%, 10%). First drafts alone: 4% [0%, 12%]. Feedback roughly triples
  the yield, from a low base (no placebo control yet: see threats). On the
  26 survivors the audit proved non-equivalent: 15% [3%, 27%]. By library: semver 29% [8%, 58%], slugify 9%,
  tabulate 9%, inflection 0%.
- **F2 (RQ2, theatre). The headline, on audited survivors.** Of the green
  drafts written for survivors the equivalence audit proved non-equivalent
  (26 of 32), **66 of 77 also passed on the mutant: 86% [72%, 97%]**. On the
  stricter set catchable through ordinary calls in the library's default
  configuration (16), **30 of 41: 73% [48%, 92%]**. Pooled over all 32 it is
  88% [75%, 97%], and a "run it, it is green" check would have accepted a
  vacuous test in 81% [65%, 96%] of episodes with any green draft. By
  construction every green draft on a never-killed survivor caught nothing,
  so also report the outcome-selected split (killable 4 of 15, 27%; never
  killed 75 of 75) and explain why neither half is the headline. Candidate
  sentence: "On bugs a test can catch, about three in four of the tests a
  small model wrote that passed would not have caught the bug they were
  written for."
- **F3 (RQ3, anatomy).** 453 drafts: 171 cut off while reasoning in comments
  (62% of first drafts, 98/157), 131 green but catching nothing, 108 wrong
  about what the code returns (failed on the original), 24 could not run, 2
  rejected statically for reading source, 17 proven. Why green drafts caught
  nothing (AST classification of 79 in condition full): 56 call the code on
  input where original and mutant agree, 21 contain no assertion at all, 2
  test a stand-in they defined themselves. Repair rate by kind: return 28%,
  binop 22%, boolop 18%, compare 12%, constant 0%.
- **F4 (RQ4, context).** Paired on seed 0: existing-tests context 5/32,
  call-graph callers 3/32, no context 3/32. Discordant pairs 2-0 in both
  comparisons: suggestive, not significant at this n. Say so.
- **F5 (ceiling, equivalence audit, done 13-14 Oct 2026).** 5 of 32
  survivors were killed by some Gemma draft. The other 27 were each given to
  a stronger agent (Claude, an AI coding agent) to kill, with every kill
  proven by `mutiny verify` and re-proven independently
  (`research/equivalence.json`, tests in `research/equivalence/`): **21
  killable, 6 equivalent, 0 unknown.** 11 of the 21 fall to an ordinary call
  (a help string, an error message, a deprecation warning, a CLI side
  effect on `sys.path`, a private helper called directly); 10 need setup (a
  stub of an optional dependency, a module-level setting, or registering a
  new inflection rule through the private `_irregular`). The equivalent six
  have one-line arguments (a branch only reached when a guard already holds;
  `[x] * 0 == [x] * -1`; `group(0) == group(1)` for a pattern that is all one
  group; truncation loops that end the same way), several backed by 20,000
  to 300,000 random differential inputs. So F1 is "the model is weak", not
  "most survivors are unkillable": repair rate on the 26 non-equivalent
  survivors is 15% [3%, 27%], on the 16 default-configuration ones 24% [7%,
  44%]. Caveat: the auditor is a different and much stronger model; say so,
  and release its tests so anyone can check them.
- **F6 (cost).** Median 141 s and about 8,500 tokens per episode on a shared
  24-core box, 10 threads, no GPU; decode 3 to 15 tokens/s depending on load.
- **F7 (harness matters more than expected).** Three pilots (16 episodes, 1
  repair) failed on the harness, not the task: the model returned the function
  instead of a test, forgot to import it, or reasoned until truncated. A
  task-first prompt, a skeleton with the import, an assistant prefill at
  `def test_` and a specific "you were cut off" message turned that into the
  numbers above. The demo case (`docs/demo`): a permission check flipped to
  allow everyone was caught by Gemma's first draft.
- **F8 (verdict trustworthiness).** Reused working copies give wrong verdicts
  in both directions because CPython trusts a stale `.pyc` (see
  `docs/ENGINEERING.md`); every check here ran in a fresh copy, twice. Any
  agent harness that reuses a checkout between candidate patches is exposed.

## Figures

- Fig 1 `fig1_repair_rate.png`: first draft vs with feedback, per library, CIs.
- Fig 2 `fig2_draft_outcomes.png`: what each draft did, by attempt number.
- Fig 3 `fig3_context_ablation.png`: full vs graph vs no context. Note: as
  drawn it pools full's 3 seeds against 1 seed for the others; for the paper,
  redraw on seed 0 only (paired), or show it as the table in F4.
- Fig 4 `fig4_theatre_kinds.png`: why green drafts caught nothing.
- Table 1: mutation runs per library (score, survivors, flaky, wall time).
- Table 2: repair metrics per library with CIs.

## Related work (to cite, verified 13 Oct 2026)

Closest prior work, added after the audit (titles and abstracts checked on
arxiv.org, 13 Oct 2026):

- Straubinger, Kreis, Lukasczyk, Fraser, *Mutation Testing via Iterative
  Large Language Model-Driven Scientific Debugging*, arXiv 2503.08182, 2025.
  Python; LLMs form hypotheses and iteratively refine tests to kill specific
  mutants, against direct prompting, retry-on-failure and Pynguin; iterative
  refinement matters; also looks at equivalent mutants. **Position:** the
  closest method; we differ in model scale (2B, CPU), in real-library
  survivors of the projects' own suites, in an executed two-run verdict per
  draft, and in measuring the vacuous green tests rather than only kills.
- Wang, Xu, Briand, Liu, *Mutation-Guided Unit Test Generation with a Large
  Language Model* (MutGen), arXiv 2506.02954, 2025. Mutation feedback in the
  prompt, 204 subjects, beats EvoSuite and vanilla prompting on mutation
  score; reports suites with 100% coverage and 4% mutation score; analyses
  live mutants. **Position:** same feedback idea at large-model scale; their
  coverage-vs-mutation gap is our demo's point; we add the per-draft theatre
  measurement and the small-model, CPU setting.
- Liang et al., *Auditing and Decomposing Feedback-Driven Evolution in LLM
  Test Generation under the Oracle Problem*, arXiv 2608.19626, 2026.
  Single-reference oracles inflate feedback gains; against a density-matched
  placebo, real feedback shows no robust benefit. **Position:** a direct threat
  to our F1 "feedback triples the yield"; our verdict uses the mutant as a
  second program (less exposed to their oracle problem), but we have no
  placebo control yet. Cite it in threats and add the control (#20).
- Tabassum et al., *VibeCheck: Assessing the Quality of LLM-Generated Unit
  Tests*, arXiv 2609.05978, 2026. IDE agents (Kiro, Antigravity, Cursor with
  Claude Sonnet 4.5) on 15 repositories: tests are often runnable but have
  weak assertions; an "execution-adequacy gap". **Position:** rubric-based
  evidence of the same failure; ours is executed against a known fault.

Earlier list:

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
- Equivalence: audited for the 27 never-killed survivors (F5,
  `research/equivalence.json`); "killable" is otherwise chosen by outcome,
  so rates on it are optimistic.
- No placebo-feedback control yet (2608.19626); F1's feedback effect may be
  partly scaffolding.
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
