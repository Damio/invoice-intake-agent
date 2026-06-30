"""Agent definition + the two function tools.

The nano agent is a cheap orchestrator: it just sequences two tool calls and
reasons about the success/failure branch. All real work lives inside the tools.
"""

from __future__ import annotations

from agents import Agent, ModelSettings, RunContextWrapper, function_tool
from openai.types.shared import Reasoning

from config import ORCHESTRATOR_EFFORT, ORCHESTRATOR_MODEL, get_logger
from extraction import load_email, parse_pdf, run_extraction
from models import AppContext
from notify import write_failure_notice, write_outputs

logger = get_logger(__name__)


@function_tool
def extract_invoice(wrapper: RunContextWrapper[AppContext]) -> str:
    """Read the inbound email and its PDF attachment and extract the invoice.

    Returns a short status string. The full structured data is stored in local
    context (never round-tripped through the model) so we pay for it once.
    """
    ctx = wrapper.context
    logger.info("Tool: extract_invoice — email=%s pdf=%s", ctx.email_path, ctx.pdf_path)

    # Validate inputs BEFORE spending any tokens — a missing file costs $0.
    try:
        email_text = load_email(ctx.email_path)
        text_layer, images = parse_pdf(ctx.pdf_path)
    except Exception as exc:
        ctx.error = f"input/parse error: {exc}"
        logger.error("Input/parse failed: %s", exc)
        return f"ERROR: could not read inputs ({exc}). Notify Customer Service of the failure."

    # The single vision+text extraction call.
    try:
        data = run_extraction(email_text, text_layer, images)
    except Exception as exc:
        ctx.error = f"extraction error: {exc}"
        logger.error("Extraction failed: %s", exc)
        return f"ERROR: extraction failed ({exc}). Notify Customer Service of the failure."

    if not images and not data.invoice_number:
        data.extraction_warnings.append(
            "no embedded image found and invoice_number missing"
        )

    ctx.invoice = data
    logger.info(
        "extract_invoice done — invoice=%s vendor=%s line_items=%d warnings=%d",
        data.invoice_number or "?",
        data.vendor_name or "unknown",
        len(data.line_items),
        len(data.extraction_warnings),
    )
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
    logger.info("Tool: notify_customer_service — output_dir=%s", ctx.output_dir)

    if ctx.invoice is None:
        path = write_failure_notice(ctx, ctx.error or "unknown error", ctx.output_dir)
        return f"Extraction failed; wrote failure notice to {path}."

    text_path, json_path = write_outputs(ctx.invoice, ctx.output_dir)
    return f"Wrote {text_path} and {json_path}."


def build_agent() -> Agent[AppContext]:
    return Agent[AppContext](
        name="Invoice Intake",
        model=ORCHESTRATOR_MODEL,
        # Routing only. keep reasoning cost low.
        model_settings=ModelSettings(reasoning=Reasoning(effort=ORCHESTRATOR_EFFORT)),
        instructions=(
            "You process exactly one invoice. "
            "Step 1: call extract_invoice. "
            "Step 2: call notify_customer_service. "
            "Call each tool at most once. "
            "If extract_invoice reports an error, STILL call notify_customer_service "
            "so Customer Service is told about the failure. "
            "When both tools have run, reply with exactly one short sentence stating "
            "what was done (e.g. 'Done — invoice extracted and Customer Service notified.'). "
            "Do NOT offer further help, ask questions, or suggest next steps."
        ),
        tools=[extract_invoice, notify_customer_service],
    )
