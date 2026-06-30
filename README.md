# Invoice-Intake Agent

A small Python project (OpenAI **Agents SDK**) that ingests an inbound email, reads
its PDF invoice attachment — including fields that live **inside an image** in the
PDF (e.g. the invoice number) — and produces a Customer Service notification: a
human-readable summary plus a structured JSON payload.

## How it works

A cheap `gpt-5-nano` agent orchestrates two tools:

1. **`extract_invoice`** — PyMuPDF pulls the PDF text layer (free) and the embedded
   image(s), then makes **one** `gpt-5-mini` vision call that returns a validated
   Pydantic `InvoiceData`. The invoice number hidden in a logo/image is read in the
   same pass as the line-item table. The result is stored in local run context.
   If — and only if — the invoice number (the business-critical field) comes back
   empty, a single targeted fallback call (`gpt-5-mini`, `effort: high`, images only)
   re-asks for just that field. It never fires on the happy path.
2. **`notify_customer_service`** — reads the context and writes the two deliverables
   into the output directory (`./data/output` by default). No model call.

The extracted data rides in local context between tools, so we pay for it once. The
run is capped at 5 turns and a single extraction call to respect credit limits. If
extraction fails, the agent still routes to the notify tool so Customer Service is
told about the failure — that branch is why this is an agent and not a script.

## Flow

```mermaid
flowchart LR
    A([Email + PDF]) --> B{{Agent}}
    B --> C[Extract invoice<br/>vision model]
    C --> D[Notify<br/>Customer Service]
    D --> E([Summary + JSON])
```

The agent runs two steps — extract, then notify. Notify always runs, so Customer
Service is told even when extraction fails. The extracted data is passed between the
two steps locally, so the model only reads it once.

## Setup

Requires [`uv`](https://docs.astral.sh/uv/).

```bash
uv sync
```

Create a `.env` file (it is gitignored) with your OpenAI key:

```bash
cp .env.example .env
# then edit .env and set OPENAI_API_KEY=sk-...
```

## Run

```bash
uv run python main.py --email ./data/input/Email.json
```

The PDF attachment is resolved automatically from the email (it references the
attachment by name). Flags:

- `--pdf ./path/to/file.pdf` — override the auto-derived attachment path.
- `--out ./some/dir` — output directory (default `./data/output`).
- `-v` / `--verbose` — DEBUG logging (default is INFO).

Progress is logged to the console, e.g.:

```
10:14:53 INFO    invoice_intake_agent: Starting invoice intake — email=… pdf=… out=./data/output
10:14:53 INFO    extraction: Parsed PDF: 3 page(s) read (cap 3), 1 embedded image(s), 4120 text chars
10:14:53 INFO    extraction: Calling gpt-5-mini (vision) — 1 text block + 1 image(s), effort=low
10:14:58 INFO    extraction: Tokens [extraction]: 4120 in + 180 out = 4300 total
10:14:58 INFO    agent: extract_invoice done — invoice=NBX-260126-0174 vendor=Northbridge… line_items=…
10:14:58 INFO    notify: Wrote human summary -> data/output/outbound_email.txt
10:14:58 INFO    notify: Wrote JSON payload -> data/output/outbound_payload.json
```

## Outputs

Written to `./data/output/` (override with `--out`; contents are gitignored):

- `outbound_email.txt` — sectioned human-readable summary (Vendor / Invoice # /
  Dates & terms / Totals & tax / Line items / Ship-to / Notes & warnings).
- `outbound_payload.json` — clean structured payload (`InvoiceData.model_dump()`)
  for downstream systems.

## Cost controls

One model call on the happy path (at most one extra on the failure path — the
invoice-number fallback); text layer sent as cheap text tokens; only embedded images
sent (no full-page renders); page cap of 3 (`PAGE_CAP`) and image cap of 4
(`MAX_IMAGES`) in `config.py`; structured output to avoid reformatting retries;
nano orchestrates while mini does the vision call; `max_turns=5`; extracted JSON
never round-trips through the model. Token usage is logged per model call
(`Tokens [extraction]: … total`) — note the vision call runs through the raw OpenAI
client inside the tool, so its spend is read from `response.usage` directly rather
than the Agents SDK's run-level usage.

## Tests

Offline unit tests (the model call is mocked, so they cost nothing to run) cover:

- the three decision branches around the business-critical invoice number —
  found on the first pass (no fallback), missing-with-images (fallback recovers it),
  missing-without-images (warns, no fallback);
- input validation — missing or malformed email, missing PDF attachment, missing PDF
  file — each raising a clean, specific error;
- the graceful-failure path — a failure notice is written when extraction can't complete;
- CLI guards — `main()` exits with code 2 (no crash, no model call) when the email file
  or API key is missing.

```bash
uv sync          # installs the dev group (pytest)
uv run pytest
```

## Layout

```
main.py        CLI entrypoint (flags, calls setup_logging)
config.py      Tuning knobs (models, effort, caps, max_turns, output dir) + logging setup
agent.py       Agent + the two @function_tool tools
extraction.py  PyMuPDF parsing + the gpt-5-mini structured call + number fallback
notify.py      Build summary + write the two output files
models.py      Pydantic schemas + AppContext
tests/         Offline pytest suite (mocked model) for the extraction branches
data/input/    Sample Email.json + Invoice.pdf (test fixtures, committed)
data/output/   Generated outbound_email.txt + outbound_payload.json (gitignored)
```

## Models

Only `gpt-5-nano` (orchestrator) and `gpt-5-mini` (vision extraction) are used.
Both — along with reasoning effort, page/image caps, `max_turns`, and the output
directory — are defined in `config.py`, the single place to tune the run.
