import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

from dotenv import load_dotenv
from langfuse import get_client, propagate_attributes
from langfuse.langchain import CallbackHandler


PROJECT_DIR = Path(__file__).resolve().parents[1]


def ollama_settings() -> tuple[str, str]:
    load_dotenv(PROJECT_DIR / ".env", override=False)
    model = os.getenv("OLLAMA_MODEL") or "qwen3:4b"
    base_url = os.getenv("OLLAMA_BASE_URL") or "http://127.0.0.1:11434"
    address = urlsplit(base_url)
    if address.scheme not in {"http", "https"} or address.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise ValueError("Set OLLAMA_BASE_URL to a local Ollama server, such as http://127.0.0.1:11434.")
    return model, base_url


async def run_with_trace(graph, messages, *, session_id: str, trace_sample: bool):
    config = {"recursion_limit": 6}
    if not trace_sample or not all(
        os.getenv(key) for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL")
    ):
        return await graph.ainvoke({"messages": messages}, config=config)

    client = get_client()
    config["callbacks"] = [CallbackHandler()]
    try:
        with client.start_as_current_observation(as_type="span", name="finsight-audit"):
            with propagate_attributes(
                session_id=session_id,
                tags=["finsight", "sample"],
                metadata={"statement": "synthetic_sample"},
            ):
                return await graph.ainvoke({"messages": messages}, config=config)
    finally:
        try:
            client.flush()
        except Exception:
            print("Langfuse could not send the sample trace.", file=sys.stderr)
