# Quorum

**Three AI agents review your contract independently. A program checks their evidence. A fourth agent tries to
prove them wrong. You only see "confirmed" on what survives.**

**[Try it live](https://quorum-agents.vercel.app)**, with a recorded run that needs no key, or
[watch the 96-second walkthrough](https://youtu.be/sq5e5hNSyAo)

Asking one model to review a contract gives you a fluent answer that may cite a clause that does not exist.
Quorum treats every model answer as a claim that has to be proven.

```mermaid
flowchart LR
  D[Document] --> P[Planner]
  P --> M[Money reviewer] & C[Commitment reviewer] & R[Risk reviewer]
  M & C & R --> E{Evidence checker<br/>no AI}
  E -- rejected, with the reason --> M & C & R
  E -- verified --> G[Merge overlapping quotes<br/>no AI]
  G --> X[Challenger]
  X --> V{Verdict rules<br/>no AI}
  V --> OK[Confirmed]
  V --> H[For a person to decide]
  V --> N[Discarded]
  OK & H & N -- useful / not useful --> S[(Track record)]
  S --> V
```

![Findings with their quotes, the checked sum and the challenger's answer](docs/results.jpg)

## What makes it different

- **A checklist with a legal basis.** The reviewers' scopes follow the Annex of EU Directive 93/13/EEC on unfair terms.
- **Section by section.** Long documents are split, because models skip clauses when they read everything at once.
- **Literal evidence.** Each finding carries a quote that code looks up in the document. If it is not there, the
  agent gets the reason and one chance to repair it. Then the finding is dropped.
- **Checked sums.** Arithmetic runs in a small safe evaluator, and its operands must appear in the document
  (apart from the unit conversions 1, 12, 100 and 365).
- **A challenger that also needs evidence.** It can only discard a finding by quoting a different passage that exists,
  and it can never discard a sum that code has checked.
- **What is missing is never "confirmed".** An omission cannot be proven with a quote, so it goes to a person.
- **Verdicts are rules, not opinions.** Doubt always goes to a person (`decide()` in `quorum/orchestrator.py`).
- **Memory.** People mark findings as useful or not. A reviewer with five or more votes and under 50% useful can no
  longer confirm on its own. Documents are never stored, only votes.

## Measured results

Ten stretches of 60 sentences from real terms of service (UNFAIR-ToS test split, CC BY 4.0), where legal experts
labelled 80 sentences as potentially unfair. One run on 30 December 2026 with two small Gemini models.

| System | Labelled sentences found | Share of flagged sentences that are labelled | Model calls |
|---|---|---|---|
| One model, one call, same checklist | 27 of 80 (34%) | 27 of 50 (54%) | 14 |
| Quorum before the checklist and sections | 22 of 80 (28%) | 22 of 60 (37%) | 69 |
| Quorum now, confirmed or for a person to decide | 58 of 80 (72%) | 58 of 140 (41%) | 154 |
| Quorum now, confirmed only | 38 of 80 (48%) | 38 of 87 (44%) | same run |

Quorum finds about twice as many as a single call, but it uses eleven times more calls and flags more sentences
that the experts did not label. Some of those are outside the eight labelled categories, such as broad content
licences; others are false alarms. It still misses more than one in four.

Choices were made on six validation stretches and the test split was run once per system. The sample is small, results
vary between runs, and the public dataset may have been in the models' training data. Afterwards, two rules were added
on what the challenger may discard; it had discarded nothing in the test run, so they do not change these figures.

Reproduce it with `uv run --env-file .env python -m benchmark.run --split test --documents 10`, adding
`--system single` for the baseline, with `QUORUM_GEMINI_MODELS=gemini-3.5-flash-lite,gemini-3.1-flash-lite`. Raw
results are in `benchmark/results/`, and the sources behind each decision in [docs/REFERENCES.md](docs/REFERENCES.md).

## Run it

Needs [uv](https://docs.astral.sh/uv/) and an API key for Gemini, OpenAI or DeepSeek.

```bash
uv sync
uv run uvicorn quorum.api:app
```

No key? Press **Watch a recorded run**: it replays a real run saved with `scripts/record.py`.

Open <http://127.0.0.1:8000>, load the sample contract and paste your key. It is used for that review and not
stored. Deployments on Vercel never use server keys: each visitor brings
their own. To keep keys on your own server instead, copy `.env.example` to `.env` and run
`uv run --env-file .env uvicorn quorum.api:app`.
With keys for several providers in `.env`, the agents are spread across them.

Tests need no key and no network: `QUORUM_DB=:memory: uv run pytest -q`

## Security and privacy

- **Nothing to steal.** Documents and keys are used in memory for one review and never written or logged. In transit
  everything goes over HTTPS, enforced with HSTS on the public site.
- **No shared keys.** A public deployment ignores server keys, so there is no secret in it. Visitors bring their own.
- **Votes stay with the visitor.** On a public site the track record lives in the browser, so strangers cannot
  poison each other's results.
- **Strict page policy.** Only the page's own script and style run (CSP with hashes), and no other site can embed it.
- **Quiet errors.** They never repeat the document or the key, and internal details stay out.

## Failure handling

| Situation | What happens |
|---|---|
| Per-minute rate limit | That model rests for as long as the provider asks and another one takes the work |
| Daily quota used up | The model is dropped for the rest of the review |
| 5xx or network error | One retry, then the agent moves to the next model. Every attempt counts in a budget of 45 calls per review |
| A model stalls for more than 25 seconds | It is dropped for the rest of the review and another model takes over |
| Malformed output | Validated with Pydantic, one retry with the error, then that agent fails |
| One reviewer fails | The review continues and is labelled as incomplete |
| The challenger fails | Nothing is confirmed; everything goes to a person |
| Instructions hidden in the document | It is delimited as untrusted data, agents have no tools with side effects, and output still has to pass the checks |

## Limits

- A literal quote proves that the text exists, not that the interpretation is right. This is not legal advice.
- Up to 40,000 characters, from pasted text or a PDF with text (4 MB, 60 pages). No scanned files.
- The text is sent to the model provider you choose.
- Results vary between runs, and the benchmark above is small and in English only. Other tests used the three fictional
  contracts in `samples/`: one full of traps, a fair one, and one in Spanish that tells AI assistants to stay quiet.
- With a free API key, a long document can take a minute or more because of per-minute limits.
- The public site does not limit how many reviews a visitor runs; the limits are those of their own API key.

## Origin and credits

Built in December 2026 for the Zyrelyx Global AI Hackathon, with Claude Code as coding assistant.
The idea of asking several models the same question comes from the author's earlier open-source project
[orquesta-mcp](https://github.com/omarquiles1/orquesta-mcp) (MIT), started in October 2026. The provider endpoints
and model names were taken from its configuration. The agents, orchestration, evidence checker, memory, API and
interface were written for Quorum. Libraries: FastAPI, Uvicorn, HTTPX, Pydantic and pypdf.

MIT License.
