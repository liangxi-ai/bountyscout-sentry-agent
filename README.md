# bountyscout-sentry-agent

**See the cost of bad agent orchestration, then fix it.** A four-file, read-only
Python agent for a DEV.to Sentry Agent Tracing Challenge submission. Native
Sentry Python SDK **3.x** spans connect deterministic policy tools, multi-step
OpenAI-compatible model calls, semantic failures, and Conversations.

> Submission starter, not an official Sentry/DEV.to integration or an assertion
> that a challenge is currently open. Check the actual challenge rules before
> submitting. Never transfer funds or generate trading volume to qualify.

## Live Sentry Agent Tracing Results

Measured on real OpenAI-compatible LLM calls instrumented with `sentry-sdk==3.1.0` (separate trace IDs `5d42b697` vs `6f4ff97e`):

| Metric | `BountyScout v1-naive` | `BountyScout v2-hardened` | Measured Reduction |
|---|---:|---:|---:|
| End-to-End Duration | `58.36 s` | `16.97 s` | **-70.93%** |
| LLM Calls | `9` | `2` | **-77.78%** |
| Tool Calls | `22` | `12` | **-45.45%** |
| Silent Retries on Broken Page | `3` (`0` errors logged) | `0` (`1` explicit `SemanticEmptyPageError`) | **100% eliminated** |
| Input Tokens (provider-reported) | `116,202` | `544` | **-99.53%** |
| Total Tokens | `120,045` | `1,782` | **-98.52%** |

![Sentry AI Agents Traces Comparison](screenshots/04_traces_table_comparison.png)
![Naive Trace Retry Storm & Token Snowball](screenshots/02_naive_trace_5d42b697.png)
![Hardened Trace Short-Circuits & Circuit Breaker](screenshots/03_hardened_trace_6f4ff97e.png)

## Architecture

```text
CLI compare ── independent trace & conversation ID per run ── Sentry AI Agents & Conversations
  ├─ invoke_agent BountyScout v1-naive
  │    ├─ execute_tool fetch_live_listings
  │    ├─ execute_tool fetch_rules_page (raw HTML + hydration noise)
  │    ├─ chat MODEL (growing history)
  │    ├─ execute_tool / chat × 3 extra shell-page retries
  │    └─ check_eligibility / score_opportunity (too late to save tokens)
  └─ invoke_agent BountyScout v2-hardened
       ├─ execute_tool fetch_live_listings
       ├─ execute_tool check_eligibility ── reject → zero model calls
       ├─ execute_tool fetch_rules_page (≤600 chars)
       │    └─ SemanticEmptyPageError → red error span → circuit open
       ├─ execute_tool score_opportunity
       └─ chat MODEL (small, isolated structured context)
```

All tools and model calls are **siblings directly under their agent root**, not
children of an already-finished chat span. This is explicit, bounded multi-step
orchestration, not unrestricted model-selected tool dispatch. Four tool schemas
are recorded in `gen_ai.tool.definitions`; the model receives only text and
returns the final assessment. No wallet, browser execution, payments, shell, or
trading capabilities exist.

## Quick start

Python **3.10+**. The only additional runtime dependency is Sentry; HTTP uses the
standard library. Tests require no packages, credentials, or network.

```sh
python3 -m venv .venv
. .venv/bin/activate
python3 -m pip install 'sentry-sdk>=3.0,<4'

# Set these in your shell / secret manager, not in source control:
# SENTRY_DSN, LLM_API_KEY, and optionally the variables below.
export LLM_BASE_URL=https://api.openai.com/v1
export LLM_MODEL=gpt-4o-mini

# Real model requests + reproducible built-in page fixtures:
python3 agent.py --mode compare --out report.json
python3 agent.py --mode hardened

# Discover and fetch real public Superteam Earn / DEV.to links:
python3 agent.py --mode compare --live --out live-report.json

# Replay your own previously captured real public pages:
python3 agent.py --mode compare --corpus public-corpus.json --out replay-report.json

# Fully offline validation (even without installing sentry-sdk):
python3 -m py_compile *.py && python3 -m unittest discover -s . -p 'test_*.py' -v
```

Set `LLM_BASE_URL` to your provider's OpenAI-compatible **API root**, usually
ending in `/v1`; the program appends `/chat/completions` (an already-complete
endpoint also works). For Gemini, use its OpenAI-compatible endpoint and the
provider's model identifier. For a local gateway, loopback HTTP such as
`http://127.0.0.1:8000/v1` is supported; authentication may be omitted.
Provider-specific capabilities and model availability remain your responsibility.

| Variable | Default | Purpose |
|---|---|---|
| `SENTRY_DSN` | unset | User-supplied Sentry project DSN; unset disables telemetry |
| `LLM_BASE_URL` | `https://api.openai.com/v1` | OpenAI-compatible API root or completion URL |
| `LLM_API_KEY` | unset | Bearer key from environment; optional for local gateways |
| `LLM_MODEL` | `gpt-4o-mini` | Provider-specific model ID |
| `SCOUT_REGION` | `GLOBAL` | Applicant region code, e.g. `UA`; not inferred from IP |

`--mode` accepts `naive`, `hardened` (default), or `compare`. `--live` and
`--corpus PATH` are mutually exclusive. `--out` writes **JSON only**, while stdout
contains JSON and, for compare, a Markdown table. Exit code `0` means the run
completed (individual rejected/circuit-open items are expected); `1` means
configuration, I/O, model, or discovery failed; invalid CLI arguments return `2`.
Initialization uses `traces_sample_rate=1.0` and `data_collection={"gen_ai": {"inputs": True, "outputs": True}}` (Sentry SDK 3.x, with `send_default_pii=True` fallback for 2.x) as required
for this demo. Every successful initialization is followed by
`sentry_sdk.flush(timeout=15)`, including runtime failures. A flush is bounded
best effort, **not a delivery acknowledgement**; confirm ingestion in Sentry.

## Corpus, reproducibility, and truthful provenance

The default is intentionally offline **for page data only**. There are six
**synthetic, public-listing-style demonstration fixtures**, not falsely attributed
real offers or authentic archived captures:

1. Global developer bounty, no capital requirement.
2. Ukraine (`UA`) region restriction.
3. A 20 USDC advance-deposit trap.
4. A $100,000 trading-volume requirement.
5. HTTP-200-style empty SPA with `id="root"` and “Please enable JavaScript”.
6. An illustrative DEV.to AI-agent challenge.

Synthetic deadlines use `2099-12-31` so the demo does not expire unexpectedly.
These values and reward sizes are NOT facts about current Superteam or DEV.to
programs. No authentic historical capture was provided with this repository.
For a factual replay, capture permitted public pages yourself, retain provenance,
and supply a UTF-8 JSON array using this contract:

```json
[
  {
    "id": "captured-public-example",
    "title": "Title copied from the public rules",
    "url": "https://dev.to/challenges",
    "html": "<main>Replace this with the complete public HTML capture, not a summary.</main>",
    "captured_at": "2026-01-01T00:00:00Z",
    "provenance": "public capture; record source and collection date",
    "region": "GLOBAL",
    "deadline": "2027-12-31",
    "deposit_usdc": 0,
    "min_volume_usd": 0,
    "reward_usd": 1000,
    "hours": 20
  }
]
```

Required fields are string `id`, `title`, `url`, `html`. The other policy/scoring
fields are optional; **omit unknown values rather than guessing zero**. Empty
arrays are valid and make zero LLM calls. `fetch_live_listings(limit=6, *, live=False,
corpus=None)` accepts limits 0–100 and returns independent copies. Invalid corpus
structure raises `ValueError`. No files are implicitly read for API credentials.

`--live` discovers real URLs, does not invent eligibility fields, and never
silently substitutes synthetic data. Missing metadata is marked *provisional*,
warned, and scores are capped at 40. A live unknown is **not verified eligible**.
Public HTML discovery may fail on 403s, changed markup, regional redirects, or
client-rendered links. Anti-bot challenges are not bypassed. The implementation
allows only HTTPS `earn.superteam.fun` and `dev.to`, validates redirects, limits
page reads to 2 MB, and uses a 20-second fetch timeout. In the development sandbox,
both public sources returned HTTP 403; live retrieval is **not certified**.
For a fair comparison, use the same captured corpus: live runs re-fetch pages and
may observe changes between rounds. Model responses/latency remain nondeterministic
even with frozen pages; only the offline HTTP fixtures make tests fully repeatable.

## Tool and policy contracts

- `fetch_rules_page(listing, compact=False)` returns unmodified raw HTML, including
  hydration JSON/style noise. It intentionally accepts semantically broken 200
  pages. Naive keeps that raw text across turns and makes three **additional**
  fetch + LLM attempts after the initial shell-page assessment. Retries are bounded.
- With `compact=True`, scripts/styles/templates/tags are removed, visible content
  is checked *before* adding metadata, and key fields plus rules fit ≤600 Python
  characters. Empty/anti-bot pages or visible text under 80 characters raise
  `SemanticEmptyPageError`. This is a conservative heuristic, not a browser or
  complete natural-language rules extractor; review compressed conclusions.
- `check_eligibility(listing)` is local I/O-free policy logic (normally <5 ms):
  `{eligible: bool, reason: str, warnings: list}`. Nonmatching regions, any positive
  deposit/volume, invalid numeric policy fields, invalid dates, and expired
  ISO dates reject. Deadline is inclusive of the current local calendar day.
- `score_opportunity(listing, eligibility)` returns `score`, `rating`, `breakdown`.
  Rejected = 0/C. Eligible: policy 30 + reward/hour contribution
  `min(40, round(reward / hours / 5))` + global access 15 + complete metadata 15.
  Missing/invalid reward or effort contributes zero. Incomplete eligibility metadata
  caps the total at 40. S ≥85, A ≥70, B ≥50, otherwise C. Scores are heuristics,
  not expected financial returns. Model prose never overrides deterministic gates.

Naive is deliberately wasteful and can incur substantial API costs. The demo
uses real API usage if `prompt_tokens` / `completion_tokens` are available;
missing counts fall back independently to `ceil(characters / 4)` and mark the
span `bountyscout.usage.estimated=true`. Counts are not fabricated to hit a target.
The offline fixture test measures accumulated request content and asserts input
token reduction ≥50%; one measured run was **95,965 → 578 (99.40%)**, with model
calls **9 → 2**, three pre-policy rejections and one immediate semantic circuit
break. These are **mock HTTP measurements**, not a claim about live provider costs.
Latency savings are measured, never enforced using artificial sleeps. A hardened
failed-tool count of 1 vs naive's 0 is desirable: the hidden 200 failure is exposed.
Savings for a zero baseline are `null` / `N/A`; increases appear negative.

## Inspecting Sentry AI Agents

1. Open **AI Agents / Agents Dashboard**, filter pipeline
   `bountyscout-triage`, and compare `BountyScout v1-naive` with
   `BountyScout v2-hardened`. Root spans carry aggregated input/output/total tokens.
2. Open **Conversations**: both rounds of `compare` share one generated
   `sentry_sdk.ai.set_conversation_id(...)` value. Individual invocations are
   independently rooted traces, and every span also has `gen_ai.conversation.id`.
3. Inspect `invoke_agent …` → `chat MODEL` and sibling `execute_tool …` spans.
   Chat spans have provider `openai` (wire-protocol provider), requested/served
   models, system instructions, tool definitions, finish reasons, usage, and
   `{role, parts}` messages. Complex attributes are serialized as **JSON**, not
   Python repr strings, for ingestion. No legacy transaction API is required.
4. The naive waterfall shows shell retries, nine model calls, and increasing
   input. Hardened shows local policy gates, two chats, bounded context, and a
   red `execute_tool fetch_rules_page` with
   `error.type=SemanticEmptyPageError`, plus a captured exception. SDK 3.1 uses
   `span.status = "error"`; an adapter also supports `set_status("error")` where
   exposed by an SDK. The root completes normally when the fault is contained.

The SDK 3.1.0 API and memory-transport envelope emission were exercised during
implementation. Real remote Sentry ingestion, dashboard rollout/permissions,
and paid LLM gateways require your own credentials and must be validated before
a public demonstration. Set a small budget first.

### Privacy and security

Only public bounty data belongs in a corpus. Raw page bodies and model inputs /
outputs intentionally become trace data; `send_default_pii=True` is enabled.
**Do not use confidential pages or user-provided secrets.** Exception local
variable capture is disabled; error bodies and credentials are not printed.
No DSN/API key is hardcoded. LLM endpoints require HTTPS except loopback, embedded
credentials are rejected, and LLM redirects are refused to prevent bearer-key
forwarding. Do not commit environment files, captures with personal data,
reports, or screenshots containing secrets. Configure Sentry scrubbing and
retention before enabling production telemetry. External text remains untrusted;
model output is advisory plain text and is never executed or rendered as HTML.

## Tests and contributing

`test_agent.py` mocks both standard-library HTTP entry points and Sentry, verifies
actual accumulated request content/usage, guardrail decisions, semantic faults,
compact bounds, immutable replay, malformed/empty corpus, response fallback,
span attributes and parentage, and CLI compare output/flush on success and error.
No mock result is the sole business assertion. Before opening a PR, run the
compile + unittest command above and keep the four-file scope focused.

## MIT License

Copyright (c) 2026 BountyScout contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
