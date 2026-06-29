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
2. **`notify_customer_service`** — reads the context and writes the two deliverables.
   No model call.

The extracted data rides in local context between tools, so we pay for it once. The
run is capped at 5 turns and a single extraction call to respect credit limits. If
extraction fails, the agent still routes to the notify tool so Customer Service is
told about the failure — that branch is why this is an agent and not a script.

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
attachment by name). Pass `--pdf ./path/to/file.pdf` to override.

## Outputs

Written to the current directory (both are gitignored):

- `outbound_email.txt` — sectioned human-readable summary (Vendor / Invoice # /
  Dates & terms / Totals & tax / Line items / Ship-to / Notes & warnings).
- `outbound_payload.json` — clean structured payload (`InvoiceData.model_dump()`)
  for downstream systems.

## Cost controls

One model call total; text layer sent as cheap text tokens; only embedded images
sent (no full-page renders); page cap of 3 (`PAGE_CAP` in `extraction.py`);
structured output to avoid reformatting retries; nano orchestrates while mini does
the one vision call; `max_turns=5`; extracted JSON never round-trips through the model.

## Layout

```
main.py        CLI entrypoint
agent.py       Agent + the two @function_tool tools
extraction.py  PyMuPDF parsing + the single gpt-5-mini structured call
notify.py      Build summary + write the two output files
models.py      Pydantic schemas + AppContext
data/input/    Sample Email.json + Invoice.pdf (test fixtures, committed)
```

## Models

Only `gpt-5-nano` (orchestrator) and `gpt-5-mini` (vision extraction) are used.
