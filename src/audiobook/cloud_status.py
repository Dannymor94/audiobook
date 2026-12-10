"""Status observations are evidence, not SDK defaults. Never submit here."""
from urllib.error import HTTPError, URLError

TERMINAL = frozenset({"complete", "error", "cancelacknowledged"})
ACTIVE = frozenset({"queued", "running", "cancelrequested"})
KNOWN = TERMINAL | ACTIVE


def parse_status(raw):
    """Only explicit recognized string states count; missing/unknown is ambiguous."""
    if not isinstance(raw, dict):
        return "unknown"
    value = raw.get("status")
    if not isinstance(value, str):
        return "unknown"
    name = value.strip().lower().replace("_", "")
    return name if name in KNOWN else "unknown"


def observe(fetch):
    """Bounded transport caller; do not map transient failure to queued or terminal."""
    try:
        raw = fetch()
    except (HTTPError, URLError, TimeoutError, ValueError, RuntimeError):
        return "unknown", {}
    return parse_status(raw), raw if isinstance(raw, dict) else {}


def next_action(state, elapsed, *, first_running_at=None, queue_limit=90,
                running_limit=60, absolute_limit=150):
    """No clock reset on unknown or queued; terminal always wins."""
    if state in TERMINAL:
        return "terminal"
    if elapsed >= absolute_limit:
        return "stop"
    if first_running_at is not None:
        return "stop" if elapsed-first_running_at >= running_limit else "poll"
    return "stop" if elapsed >= queue_limit else "poll"


def require_stop_ack(raw):
    """HTTP 200 is not success if the provider reports a logical error."""
    if not isinstance(raw, dict):
        raise RuntimeError("STOP_ACK_INVALID")
    for key in ("errorMessage", "error_message", "error"):
        if key in raw and raw[key] not in (None, ""):
            raise RuntimeError("STOP_REJECTED")
    if "code" in raw and (type(raw["code"]) is not int or raw["code"] >= 400):
        raise RuntimeError("STOP_REJECTED")
    # Accepted request only; never proof of a terminal worker.
    return "accepted_unverified"
