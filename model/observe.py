import contextlib
import json
import os
import socket
from urllib.parse import urlparse


SWITCH = "PHOENIX_TRACING"
ENDPOINT = "PHOENIX_COLLECTOR_ENDPOINT"
PROJECT = "PHOENIX_PROJECT_NAME"
DEFAULT_ENDPOINT = "http://127.0.0.1:6006"
DEFAULT_PROJECT = "meeting-notes-helper"
MAX_VALUE = 2000

state = {"tried": False, "provider": None, "tracer": None, "problem": None}


def wanted():
    return os.environ.get(SWITCH, "").strip().lower() in ("1", "true", "yes", "on")


def endpoint():
    return os.environ.get(ENDPOINT, DEFAULT_ENDPOINT)


def traces_url():
    url = endpoint().rstrip("/")
    return url if urlparse(url).path.strip("/") else url + "/v1/traces"


def reachable(url):
    parts = urlparse(url if "//" in url else "//" + url)
    try:
        port = parts.port or (443 if parts.scheme == "https" else 80)
        socket.create_connection((parts.hostname, port), timeout=5).close()
    except (OSError, ValueError, TypeError):
        return False
    return True


def start():
    if not wanted():
        return False
    if state["tried"]:
        return state["tracer"] is not None
    state["tried"] = True
    try:
        from openinference.instrumentation.ollama import OllamaInstrumentor
        from phoenix.otel import register
    except ImportError as exc:
        state["problem"] = (f"{exc}. Install it with: pip install arize-phoenix-otel "
                            "openinference-instrumentation-ollama")
        return False
    if not reachable(endpoint()):
        state["problem"] = (f"nothing is listening at {endpoint()}. Start Phoenix with: phoenix serve "
                            "(and leave that window open)")
        return False
    try:
        provider = register(project_name=os.environ.get(PROJECT, DEFAULT_PROJECT), endpoint=traces_url(),
                            batch=True, verbose=False)
        OllamaInstrumentor().instrument(tracer_provider=provider)
        state["provider"] = provider
        state["tracer"] = provider.get_tracer("meeting_agent")
    except Exception as exc:
        state["problem"] = f"{type(exc).__name__}: {exc}"
    return state["tracer"] is not None


def status():
    if not wanted():
        return None
    if state["tracer"] is not None:
        return {"on": True, "endpoint": endpoint(), "project": os.environ.get(PROJECT, DEFAULT_PROJECT)}
    return {"on": False, "problem": state["problem"] or "tracing was not started"}


def flush():
    provider = state["provider"]
    if provider is None:
        return
    try:
        provider.force_flush(timeout_millis=3000)
    except Exception:
        pass


def clean(value):
    if isinstance(value, (bool, int, float)):
        return value
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= MAX_VALUE else text[:MAX_VALUE] + "..."


def annotate(current, **attributes):
    if current is None:
        return
    for key, value in attributes.items():
        if value is not None:
            current.set_attribute(key, clean(value))


@contextlib.contextmanager
def span(name, kind="CHAIN", **attributes):
    tracer = state["tracer"]
    if tracer is None:
        yield None
        return
    with tracer.start_as_current_span(name) as current:
        current.set_attribute("openinference.span.kind", kind)
        annotate(current, **attributes)
        yield current
