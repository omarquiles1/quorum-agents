# Quorum

**Three AI agents review your contract independently. A program checks their evidence. A fourth agent tries to
prove them wrong. You only see "confirmed" on what survives.**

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

## What makes it different

- **Literal evidence.** Each finding carries a quote that code looks up in the document. If it is not there, the
  agent gets the reason and one chance to repair it. Then the finding is dropped.
- **Checked sums.** Arithmetic runs in a small safe evaluator, and its operands must appear in the document
  (apart from the unit conversions 1, 12, 100 and 365).
- **A challenger that also needs evidence.** It can only discard a finding with a passage that exists.
- **Verdicts are rules, not opinions.** Doubt always goes to a person (`decide()` in `quorum/orchestrator.py`).
- **Memory.** People mark findings as useful or not. A reviewer with five or more votes and under 50% useful can no
  longer confirm on its own. Documents are never stored, only votes.

## Run it

Needs [uv](https://docs.astral.sh/uv/) and an API key for Gemini, OpenAI or DeepSeek.

```bash
uv sync
uv run uvicorn quorum.api:app
```

Open <http://127.0.0.1:8000>, load the sample contract and paste your key. It is used for that review and not
stored. To keep keys on the server instead, copy `.env.example` to `.env` and add `--env-file .env`.
With keys for several providers in `.env`, the agents are spread across them.

Tests need no key and no network: `QUORUM_DB=:memory: uv run pytest -q`

## Failure handling

| Situation | What happens |
|---|---|
| Rate limit, 5xx or network error | Up to 3 retries with backoff, all counted in a budget of 20 calls per review |
| Malformed output | Validated with Pydantic, one retry with the error, then that agent fails |
| One reviewer fails | The review continues and is labelled as incomplete |
| The challenger fails | Nothing is confirmed; everything goes to a person |
| Instructions hidden in the document | It is delimited as untrusted data, agents have no tools with side effects, and output still has to pass the checks |

## Limits

- A literal quote proves that the text exists, not that the interpretation is right. This is not legal advice.
- Plain text up to 40,000 characters. No PDF or scanned files yet.
- The text is sent to the model provider you choose.
- No accuracy benchmark has been run.

## Origin and credits

Built in December 2026 for the Zyrelyx Global AI Hackathon, with Claude Code as coding assistant.
The idea of asking several models the same question comes from the author's earlier open-source project
[orquesta-mcp](https://github.com/omarquiles1/orquesta-mcp) (MIT), started in October 2026. The provider endpoints
and model names were taken from its configuration. The agents, orchestration, evidence checker, memory, API and
interface were written for Quorum. Libraries: FastAPI, Uvicorn, HTTPX and Pydantic.

MIT License.
