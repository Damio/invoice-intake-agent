"""Agent definition + the two function tools.

The nano agent is a cheap orchestrator: it just sequences two tool calls and
reasons about the success/failure branch. All real work lives inside the tools.
"""

from __future__ import annotations

from agents import Agent, ModelSettings, RunContextWrapper, function_tool

from extraction import load_email, parse_pdf, run_extraction
from models import AppContext
from notify import write_failure_notice, write_outputs

# Cheap orchestrator. nano is reliable at sequencing two tool calls. If its
# tool-calling ever looks flaky, switch this one string to "gpt-5-mini".
ORCHESTRATOR_MODEL = "gpt-5-nano"


@function_tool
def extract_invoice(wrapper: RunContextWrapper[AppContext]) -> str:
    """Read the inbound email and its PDF attachment and extract the invoice.

    Returns a short status string. The full structured data is stored in local
    context (never round-tripped through the model) so we pay for it once.
    """
    ctx = wrapper.context

    # Validate inputs BEFORE spending any tokens — a missing file costs $0.
    try:
        email_text = load_email(ctx.email_path)
        text_layer, images = parse_pdf(ctx.pdf_path)
    except Exception as exc:
        ctx.error = f"input/parse error: {exc}"
        return f"ERROR: could not read inputs ({exc}). Notify Customer Service of the failure."

    # The single vision+text extraction call.
    try:
        data = run_extraction(email_text, text_layer, images)
    except Exception as exc:
        ctx.error = f"extraction error: {exc}"
        return f"ERROR: extraction failed ({exc}). Notify Customer Service of the failure."

    if not images and not data.invoice_number:
        data.extraction_warnings.append(
            "no embedded image found and invoice_number missing"
        )

    ctx.invoice = data
    return (
        f"Extracted invoice {data.invoice_number or '?'} from "
        f"{data.vendor_name or 'unknown vendor'} with {len(data.line_items)} line items."
    )


@function_tool
def notify_customer_service(wrapper: RunContextWrapper[AppContext]) -> str:
    """Write the Customer Service notification: a human summary + a JSON payload.

    On extraction failure, writes a failure notice instead — CS always hears back.
    """
    ctx = wrapper.context

    if ctx.invoice is None:
        path = write_failure_notice(ctx, ctx.error or "unknown error")
        return f"Extraction failed; wrote failure notice to {path}."

    text_path, json_path = write_outputs(ctx.invoice)
    return f"Wrote {text_path} and {json_path}."


def build_agent() -> Agent[AppContext]:
    return Agent[AppContext](
        name="Invoice Intake",
        model=ORCHESTRATOR_MODEL,
        # Routing only — keep reasoning cheap.
        model_settings=ModelSettings(reasoning={"effort": "low"}),
        instructions=(
            "You process exactly one invoice. "
            "Step 1: call extract_invoice. "
            "Step 2: call notify_customer_service. "
            "Then stop and report done. Call each tool at most once. "
            "If extract_invoice reports an error, STILL call notify_customer_service "
            "so Customer Service is told about the failure, then stop."
        ),
        tools=[extract_invoice, notify_customer_service],
    )
