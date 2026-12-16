#!/usr/bin/env python3
"""Render the narrated FinSight project demo on macOS."""

from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
OUTPUT = ROOT / "Demonstration" / "finsight-demo.mp4"
SIZE = (1280, 720)
BACKGROUND = "#0b1220"
PANEL = "#111c2e"
PANEL_LIGHT = "#16243a"
TEXT = "#f0f5fb"
MUTED = "#a9b8cb"
GREEN = "#67e8b1"
BLUE = "#75b9ff"
YELLOW = "#ffd166"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    name = "Arial Bold.ttf" if bold else "Arial.ttf"
    path = Path("/System/Library/Fonts/Supplemental") / name
    return ImageFont.truetype(str(path), size=size)


def wrap(draw: ImageDraw.ImageDraw, text: str, face: ImageFont.FreeTypeFont, width: int):
    lines: list[str] = []
    current = ""
    for word in text.split():
        candidate = f"{current} {word}".strip()
        if draw.textlength(candidate, font=face) <= width or not current:
            current = candidate
        else:
            lines.append(current)
            current = word
    if current:
        lines.append(current)
    return lines


def draw_text_block(draw, text, xy, face, fill, width, gap=8):
    x, y = xy
    for paragraph in text.split("\n"):
        for line in wrap(draw, paragraph, face, width):
            draw.text((x, y), line, font=face, fill=fill)
            y += face.size + gap
        y += gap
    return y


def make_slide(scene, index, total):
    image = Image.new("RGB", SIZE, BACKGROUND)
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, SIZE[0], 10), fill=GREEN)
    draw.text((64, 34), "FINSIGHT AI", font=font(18, True), fill=GREEN)
    draw.text((220, 34), "PROJECT WALKTHROUGH", font=font(18), fill=MUTED)
    draw.text((1085, 34), f"{index:02}/{total:02}", font=font(18, True), fill=MUTED)
    draw.line((64, 72, 1216, 72), fill="#26354b", width=2)
    draw.text((64, 105), scene["section"].upper(), font=font(16, True), fill=BLUE)
    draw.text((64, 138), scene["title"], font=font(38, True), fill=TEXT)
    draw.rounded_rectangle((64, 212, 1216, 632), radius=20, fill=PANEL)

    if scene.get("terminal"):
        left_width = 500
        draw_text_block(draw, scene["body"], (92, 248), font(23), MUTED, left_width, 12)
        x0, y0, x1, y1 = 625, 240, 1184, 605
        draw.rounded_rectangle((x0, y0, x1, y1), radius=14, fill="#080d16", outline="#293b52", width=2)
        draw.ellipse((x0 + 20, y0 + 18, x0 + 32, y0 + 30), fill="#ff6b6b")
        draw.ellipse((x0 + 42, y0 + 18, x0 + 54, y0 + 30), fill="#ffd166")
        draw.ellipse((x0 + 64, y0 + 18, x0 + 76, y0 + 30), fill="#67e8b1")
        draw.text((x0 + 22, y0 + 52), "finsight  ·  synthetic sample", font=font(15), fill=MUTED)
        yy = y0 + 92
        for row in scene["terminal"]:
            color = GREEN if row.startswith("FinSight:") or row.startswith("PASS") else (BLUE if row.startswith("$") else TEXT)
            for line in wrap(draw, row, font(17), x1 - x0 - 44):
                draw.text((x0 + 22, yy), line, font=font(17), fill=color)
                yy += 25
            yy += 5
    else:
        draw_text_block(draw, scene["body"], (92, 248), font(24), MUTED, 1080, 14)
        if scene.get("cards"):
            cards = scene["cards"]
            count = len(cards)
            card_w = 1060 // count
            y0 = 466
            for i, (label, value, note) in enumerate(cards):
                x0 = 92 + i * card_w
                x1 = x0 + card_w - 16
                draw.rounded_rectangle((x0, y0, x1, 588), radius=14, fill=PANEL_LIGHT)
                draw.text((x0 + 18, y0 + 16), label, font=font(15, True), fill=MUTED)
                draw.text((x0 + 18, y0 + 42), value, font=font(27, True), fill=GREEN)
                draw.text((x0 + 18, y0 + 82), note, font=font(13), fill=MUTED)

    draw.text((64, 660), "Synthetic example statement  •  No personal transaction data", font=font(15), fill=MUTED)
    draw.rectangle((64, 697, 1216, 704), fill="#24334a")
    image.save(scene["path"])
    return image


SCENES = [
    {
        "section": "01 · Introduction",
        "title": "Turn a bank CSV into a clear audit",
        "body": "FinSight is an expense auditor for Indian bank and UPI transaction statements. This walkthrough follows the Agent project track: load a statement, calculate an audit, ask questions in plain language, and inspect the evidence behind the answer. Every example here uses the bundled synthetic CSV.",
        "cards": [("TRACK", "Agent", "local-first statement analysis"), ("INPUT", "CSV", "bank or UPI transactions"), ("OUTPUT", "Auditable", "calculated from matching rows")],
        "narration": "Hello. This is a walkthrough of FinSight AI, an intelligent financial analytics and expense auditing project. The assignment track is Agent. The problem is practical: a bank statement can contain many rows, and it is tedious to total spending, find repeated charges, compare months, and answer specific questions by hand. FinSight accepts a transaction CSV, builds a readable audit, and lets a user ask questions about the rows. We will use only the included synthetic statement, so no personal financial information appears in this demo. I will show what the application does, how the agent gets its answers, and where its limits are. The key design decision is that the model helps interpret a question, while Python calculates the financial result from the selected transactions. That makes the answer inspectable instead of relying on a model to do arithmetic from memory.",
    },
    {
        "section": "02 · The problem and approach",
        "title": "Questions should resolve to statement rows",
        "body": "A useful answer needs more than fluent wording. FinSight validates the CSV, identifies the requested metric and filters, applies them to the data, and returns the calculated result with its scope. When the statement lacks a needed field or the question is ambiguous, the app should disclose that limit or ask for clarification.",
        "cards": [("QUESTION", "Interpret", "operation and filters"), ("DATA", "Validate", "dates, amounts, direction"), ("ANSWER", "Calculate", "deterministic Python result")],
        "narration": "A financial question can be phrased in many different ways. A person might ask what they spent last month, which merchant appeared most often, or whether groceries cost more than entertainment. Hard-coding one sentence at a time does not scale. FinSight instead maps a question to a supported operation and filters, validates that plan against the selected statement, and runs the calculation in Python. The output includes the metric and the scope that was used, such as a month, category, merchant, or payment method. The application also needs to be careful with missing data. If there is no category column, a category may be inferred from merchant or description text, and the answer says so. If a question asks for a current balance that transaction rows cannot establish, the app should not invent one. This is a bounded transaction analysis tool, not a guarantee that every financial question or CSV schema can be answered.",
    },
    {
        "section": "03 · Dataset and template",
        "title": "Four fields start a basic audit",
        "body": "The template begins with date, description, amount, and type. Optional fields add context: reference, transaction time, merchant, category, payment method, account label, currency, transaction kind, and a related reference. Users should include optional values when their statement provides them.",
        "cards": [("REQUIRED", "date", "when it happened"), ("REQUIRED", "description", "what the row says"), ("REQUIRED", "amount + type", "value and debit/credit")],
        "narration": "The project includes a CSV template so a user can see the expected format before importing a statement. Four columns support the basic audit: date, description, amount, and type. Type distinguishes a debit from a credit. Optional columns add information that makes later answers more useful: a transaction reference, transaction time, merchant, category, payment method, account label, currency, transaction kind, and a reference linking an adjustment to its original purchase. A user should not fill fields with guesses. If a bank export lacks a time or category, the application can still process the available transaction data, but it cannot answer a time-based question or confidently group categories that are not supplied. The importer accepts several common bank export shapes, including separate debit and credit columns and signed amounts when the column is clearly named. It does not accept every spreadsheet or currency format. The user guide explains which headers the current version recognizes and how to prepare an unfamiliar statement.",
    },
    {
        "section": "04 · Sample audit",
        "title": "See totals, categories, duplicates, and refunds",
        "body": "The sample contains 22 transactions across three months. The summary separates gross spending from credits, groups spending by month and category, and flags a possible duplicate for review. It also links a refund to its original purchase when the reference is available.",
        "terminal": ["$ ./finsight  →  choose 1", "Audit summary · 22 transactions", "Gross spending: ₹9,597.25", "Total credits:  ₹152,200.00", "Possible duplicate groups: 1", "Line 20 · Refund · ₹200.00"],
        "narration": "The bundled sample has twenty-two transactions across September, October, and November of twenty twenty-six. The audit summary reports gross spending of nine thousand five hundred ninety-seven rupees and twenty-five paise, and total credits of one hundred fifty-two thousand two hundred rupees. It shows monthly totals and category totals separately. That helps a user see both when spending happened and what kinds of purchases were recorded. The audit also identifies one possible duplicate group. It does not delete or automatically reverse that amount. It gives the relevant line numbers and reason so the user can check the original statement. Finally, the sample has a two-hundred-rupee refund linked to its original purchase. Refunds and transfers matter because treating all credits as salary or subtracting transfers from spending would give a misleading result. The tool shows the source rows and assumptions so a person can review them.",
    },
    {
        "section": "05 · Ask a direct question",
        "title": "A simple month total uses a direct tool",
        "body": "For a common monthly spending question, FinSight uses the monthly totals route. This output was run against the bundled sample through the local agent and Filesystem MCP tool.",
        "terminal": ["$ ./finsight --ask 'How much did I spend in November?'", "FinSight: Gross spending in November 2026: ₹3,623.50.", "Tools used: monthly_burn"],
        "narration": "Here is the first live agent question. I asked, how much did I spend in November? The result is three thousand six hundred twenty-three rupees and fifty paise for November twenty twenty-six. FinSight selected the monthly burn tool. This is a direct route for a common question. The selected tool calculates from the statement, so the response is not an arithmetic guess generated by the language model. The CLI also displays which tool handled the question. For this direct route the model does not need to generate a query plan. In a separate Langfuse trace, this path appears as an answer chain followed by the monthly totals tool. Because there was no model call on this path, there is no model generation or token count in that trace. Showing that distinction is important: a trace should reflect what actually ran, rather than claiming every question invoked the model.",
    },
    {
        "section": "06 · Combined question",
        "title": "Plain language can combine several filters",
        "body": "This question asks for gross spending in November with a merchant, payment method, and category filter. The query planner selected one matching transaction. Because the CSV lacks a supplied category value, FinSight clearly labels the category as inferred.",
        "terminal": ["$ ./finsight --ask 'How much did I spend at Fresh Basket by UPI for Groceries in November 2026?'", "FinSight: Gross spending (month: 2026-11, category: Groceries, merchant: Fresh Basket, payment method: upi): ₹1,600.00.", "Tools used: query_statement"],
        "narration": "Now the question is more specific: how much did I spend at Fresh Basket by UPI for Groceries in November twenty twenty-six? This was run through the model-based query planner and the statement query tool. The returned total is one thousand six hundred rupees. The output shows the month, category, merchant, and payment method that were applied. It also says that the category label was inferred from the merchant or description text for this debit, and asks the user to verify the label. That disclosure is important because the sample CSV does not contain an explicit category column. An inferred category is useful for exploration, but it is weaker evidence than a category written in the bank export. The query result itself is calculated from the matching row. The model's job is to help interpret the wording and select the filters; the transaction engine checks those filters and calculates the amount.",
    },
    {
        "section": "07 · Guardrails and limits",
        "title": "Good answers state uncertainty",
        "body": "FinSight supports transaction questions grounded in the selected CSV. It can request clarification when a filter is unclear, disclose missing fields, and reject requests the statement cannot establish. It currently targets INR transaction statements with recognized headers.",
        "cards": [("MISSING DATA", "Disclose", "no time or category column"), ("AMBIGUOUS", "Clarify", "ask which value or field"), ("OUT OF SCOPE", "Decline", "no current balance from rows")],
        "narration": "An agent should not pretend that every question has a reliable answer. FinSight asks for clarification if the wording leaves a material filter ambiguous or asks for multiple possible values in a field where the user has not been clear. It can say when a needed column is missing. For example, hourly spending cannot be derived from a statement that has no transaction times. Category totals should be treated cautiously when labels were inferred instead of supplied. A list of transactions does not establish a current account balance, net worth, tax liability, investment value, affordability, or a forecast of future spending. The application declines those questions because the CSV does not contain enough evidence. The current importer focuses on Indian rupee transaction statements with recognized headers. A completely different financial dataset, such as investment valuations or multi-currency general ledgers, needs explicit schema support before reliable answers can be claimed. Accuracy comes from stating the supported scope and refusing unsupported conclusions.",
    },
    {
        "section": "08 · How the agent works",
        "title": "Local model, read-only file access, Python totals",
        "body": "Ollama runs Qwen3 4B locally. LangGraph coordinates the question flow. A read-only Filesystem MCP server exposes a temporary copy of the selected CSV. Local Python tools validate the query and calculate totals, breakdowns, rankings, and duplicate checks.",
        "cards": [("MODEL", "Qwen3 4B", "local Ollama runtime"), ("ACCESS", "Read-only MCP", "temporary CSV copy"), ("CALCULATION", "Python", "validated deterministic tools")],
        "narration": "FinSight uses a local Ollama model named Qwen3 four B to interpret free-form questions that need planning. LangGraph coordinates the steps. When the agent opens a statement, the file is copied into a temporary directory and exposed to a read-only Filesystem MCP server. The available MCP tool cannot edit the original statement. FinSight's local Python audit tools validate the proposed operation and filters, read the rows, and perform the calculation. They support totals, counts, averages, grouped breakdowns, comparisons, rankings, transaction lists, and duplicate checks within the supported schema. The flow separates language interpretation from financial arithmetic. A language model can be uncertain or make a parsing mistake, so the application checks the plan and can ask the user to clarify instead of silently accepting an invalid request. The tools and model run on the user's machine. Optional Langfuse tracing is enabled for the bundled synthetic sample only; questions and results from a personal CSV are kept out of that trace path.",
    },
    {
        "section": "09 · Observability",
        "title": "Langfuse shows the real model and tool path",
        "body": "The planner trace records the synthetic question, Qwen3 4B generation, session and sample tags, query filters, successful tool result, and final answer. It reports 1,270 model tokens and a 26.93-second end-to-end trace for this run.",
        "cards": [("TRACE", "Qwen3 4B", "model generation recorded"), ("USAGE", "1,270", "input plus output tokens"), ("TOOL", "Success", "one matching transaction")],
        "narration": "Langfuse provides observability for the sample run. The planner trace records the synthetic question and the model generation, along with a session identifier and the FinSight and sample tags. The model in this run was Qwen3 four B. Langfuse recorded one thousand one hundred eighty-eight input tokens and eighty-two output tokens, for one thousand two hundred seventy total. The root trace took about twenty-six point nine seconds, including this local model and tool execution. The tool span shows the query operation, the November month, Fresh Basket, UPI, and Groceries filters. It returned one matching transaction and a total of one hundred sixty thousand paise, or sixteen hundred rupees. The final answer discloses that category inference was used. This trace is saved as sanitized JSON in the project so the evaluation can be reviewed without sharing the API key or personal financial data.",
    },
    {
        "section": "10 · Evaluation",
        "title": "The deterministic checks pass 12 of 12",
        "body": "The curated set checks reviewed query plans and exact expected calculations against the sample CSV. Langfuse reports 1.00 exact-result match and 1.00 field accuracy. These scores evaluate the calculation stage, not every possible model interpretation.",
        "terminal": ["$ .venv/bin/python Evaluation/run_local_eval.py", "PASS whole_statement_spending", "PASS november_spending", "PASS highest_spending_day", "12/12 cases passed", "Langfuse exact match: 1.00 · field accuracy: 1.00"],
        "narration": "The project has a small curated evaluation set of twelve questions with reviewed query plans and exact expected results. Running the local evaluator now returns twelve out of twelve cases passed. The cases include whole statement spending, a November total, income, credits, refund count, net spending, a category total, merchant spending, a transaction count, duplicate groups, monthly spending, and the highest spending day. The same twelve validated query plans were sent to a Langfuse dataset experiment. Exact result match scored one point zero zero, and field accuracy scored one point zero zero. These are useful checks, but we need to define what they do not prove. This experiment checks deterministic calculations after a query plan has already been supplied. It does not prove that Ollama will understand every new wording. Separate generated model and end-to-end checks cover broader phrasings and several CSV shapes, but even those finite test sets cannot guarantee every user question or arbitrary dataset. Evaluation should expand from real failures over time.",
    },
    {
        "section": "11 · What works today",
        "title": "A focused transaction auditor, with clear boundaries",
        "body": "The current version imports supported INR bank and UPI CSV layouts, runs a sample or custom statement audit, answers grounded transaction questions, and records synthetic sample traces. Broader dataset types and unsupported financial conclusions remain out of scope.",
        "cards": [("WORKS", "CSV audit", "totals and review flags"), ("WORKS", "Agent Q&A", "filters on transaction rows"), ("NEXT", "More schemas", "broaden with validated tests")],
        "narration": "To summarize what exists today: a user can start the CLI, use the included synthetic statement, or choose a supported CSV to audit. FinSight shows spending and credit totals, month and category summaries, possible duplicate charges, and linked refunds. The agent can answer supported questions about the selected transaction rows, using direct deterministic tools for common metrics and query planning for combined filters. Optional Langfuse traces and a curated dataset evaluation provide evidence about the local sample behavior. The code and README describe the supported fields, assumptions, setup, and limitations. The next work should focus on more validated CSV layouts and careful evaluation against held-out statements, not on claiming universal understanding. In financial software, a narrow, verifiable answer is more useful than a confident answer based on a field the dataset never contained.",
    },
    {
        "section": "12 · Closing",
        "title": "FinSight makes statement answers checkable",
        "body": "The project combines CSV validation, local language understanding, read-only tools, deterministic calculations, explicit uncertainty, and repeatable evaluation. Always review inferred categories and possible duplicates against the original bank statement.",
        "cards": [("INPUT", "Your CSV", "supported INR layout"), ("PROCESS", "Agent + Python", "question then calculation"), ("RESULT", "Traceable", "scope and assumptions shown")],
        "narration": "That is FinSight AI. It turns a supported bank or UPI transaction CSV into a readable audit and a question-answering interface grounded in the transaction rows. It uses a local model to interpret questions, read-only file access through MCP, and Python tools for calculations. The demo showed a monthly total, a combined-filter question, category uncertainty, a Langfuse trace, and the current twelve-case deterministic evaluation. Review inferred categories, potential duplicates, and any answer against the original bank statement before acting on it. The project does not promise perfect answers for every question or every financial dataset. It shows its scope and makes the calculation path reviewable. Thank you for watching this FinSight project walkthrough.",
    },
]


def main():
    if not Path("/usr/bin/say").exists():
        raise SystemExit("This renderer needs macOS text-to-speech (`say`).")
    if not subprocess.run(["ffmpeg", "-version"], capture_output=True).returncode == 0:
        raise SystemExit("Install ffmpeg to render the MP4.")
    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="finsight-demo-") as temp:
        work = Path(temp)
        segments = []
        for number, scene in enumerate(SCENES, 1):
            slide = work / f"slide-{number:02}.png"
            audio = work / f"voice-{number:02}.aiff"
            clip = work / f"scene-{number:02}.mp4"
            scene["path"] = slide
            make_slide(scene, number, len(SCENES))
            subprocess.run(["say", "-v", "Aman", "-r", "150", "-o", str(audio), scene["narration"]], check=True)
            probe = subprocess.run(
                ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(audio)],
                capture_output=True, text=True, check=True,
            )
            duration = float(json.loads(probe.stdout)["format"]["duration"]) + 0.7
            subprocess.run([
                "ffmpeg", "-loglevel", "error", "-y", "-loop", "1", "-framerate", "30", "-i", str(slide),
                "-i", str(audio), "-vf", "format=yuv420p", "-af", "apad=pad_dur=0.7", "-t", f"{duration:.3f}",
                "-c:v", "libx264", "-preset", "veryfast", "-tune", "stillimage", "-pix_fmt", "yuv420p",
                "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-movflags", "+faststart", str(clip),
            ], check=True)
            segments.append(clip)
            print(f"Rendered narration and slide {number}/{len(SCENES)} ({duration:.1f}s)", flush=True)

        playlist = work / "segments.txt"
        playlist.write_text("".join(f"file '{path.as_posix()}'\n" for path in segments))
        subprocess.run([
            "ffmpeg", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(playlist),
            "-c", "copy", "-movflags", "+faststart", str(OUTPUT),
        ], check=True)

    metadata = subprocess.run([
        "ffprobe", "-v", "error", "-show_entries", "format=duration,size:stream=codec_name,width,height",
        "-of", "json", str(OUTPUT),
    ], capture_output=True, text=True, check=True)
    print(f"Created {OUTPUT.relative_to(ROOT)}")
    print(metadata.stdout)


if __name__ == "__main__":
    main()
