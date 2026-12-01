"""Register Phoenix once in the API and once in the worker."""

from __future__ import annotations

import logging
import os

from copilot.obs.redact import RedactingProcessor

log = logging.getLogger(__name__)

_enabled = False


def tracing_enabled() -> bool:
    return _enabled


def set_tracing_enabled(enabled: bool) -> None:
    """Tests turn this on around an in-memory exporter. Production uses setup_tracing."""
    global _enabled
    _enabled = enabled


def setup_tracing(settings) -> None:
    """Export spans to Phoenix. A collector that is down does not stop the process."""
    global _enabled
    endpoint = str(getattr(settings, "phoenix_collector_endpoint", "") or "").strip()
    if not endpoint or _enabled:
        return
    try:
        from phoenix.otel import register

        os.environ["PHOENIX_COLLECTOR_ENDPOINT"] = endpoint
        project_name = getattr(settings, "phoenix_project_name", None) or "creative-copilot"
        os.environ["PHOENIX_PROJECT_NAME"] = project_name
        provider = register(
            project_name=project_name,
            batch=True,
            auto_instrument=True,
            verbose=False,
        )
        provider.add_span_processor(RedactingProcessor(), replace_default_processor=False)
    except Exception:
        log.exception("tracing did not start")
        return
    _enabled = True
