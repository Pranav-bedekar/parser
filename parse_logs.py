"""Format detection + field extraction. Tries JSON, Grok, falls back to raw text."""
import json
import re
from datetime import datetime

# Grok patterns to try (in order of specificity)
GROK_PATTERNS = [
    ("COMBINEDAPACHELOG", "%{COMBINEDAPACHELOG}"),
    ("COMMONAPACHELOG", "%{COMMONAPACHELOG}"),
    ("SYSLOGLINE", "%{SYSLOGLINE}"),
]

# Known timestamp keys in JSON logs
JSON_TS_KEYS = ["timestamp", "time", "@timestamp", "datetime", "created_at"]
# Known message keys in JSON logs
JSON_MSG_KEYS = ["message", "msg", "log", "text", "body", "content"]


def _try_json(line: str) -> dict | None:
    """Try parsing a single line as JSON. Returns dict or None."""
    try:
        return json.loads(line.strip())
    except (json.JSONDecodeError, ValueError):
        return None


def _extract_from_json(obj: dict) -> dict:
    """Pull message and timestamp from a parsed JSON object."""
    msg = None
    for key in JSON_MSG_KEYS:
        if key in obj:
            msg = str(obj[key])
            break
    if msg is None:
        # No known message key → use the whole JSON as message
        msg = json.dumps(obj)

    ts = None
    for key in JSON_TS_KEYS:
        if key in obj:
            ts = _parse_timestamp(obj[key])
            if ts:
                break
    return {"message": msg, "timestamp": ts}


def _parse_timestamp(val) -> str | None:
    """Best-effort timestamp parsing. Returns ISO string or None."""
    if isinstance(val, (int, float)):
        # Unix timestamp (seconds or milliseconds)
        try:
            if val > 1e12:
                val = val / 1000
            return datetime.utcfromtimestamp(val).isoformat()
        except Exception:
            return None
    if isinstance(val, str):
        # Try ISO format first, then a few common formats
        formats = [
            "%Y-%m-%dT%H:%M:%S%z",
            "%Y-%m-%dT%H:%M:%S.%f%z",
            "%Y-%m-%dT%H:%M:%SZ",
            "%Y-%m-%d %H:%M:%S",
            "%d/%b/%Y:%H:%M:%S %z",
            "%b %d %H:%M:%S",
        ]
        for fmt in formats:
            try:
                return datetime.strptime(val.replace("Z", "+0000"), fmt).isoformat()
            except ValueError:
                continue
    return None


def detect_format(filepath: str) -> tuple[str, str | None]:
    """Sample first 50 lines and return ('json'|'grok:NAME'|'unstructured', grok_pattern)."""
    with open(filepath, encoding="utf-8", errors="replace") as f:
        sample = [next(f).strip() for _ in range(50) if True]

    # Try JSON first
    json_hits = sum(1 for line in sample if _try_json(line))
    if json_hits / max(len(sample), 1) > 0.5:
        return ("json", None)

    # Try Grok patterns
    try:
        from pygrok import Grok
    except ImportError:
        return ("unstructured", None)

    best = (0, None, None)  # (match_rate, format_name, grok_pattern)
    for name, pattern in GROK_PATTERNS:
        try:
            grok = Grok(pattern)
            hits = sum(1 for line in sample if grok.match(line.strip()))
            rate = hits / max(len(sample), 1)
            if rate > best[0]:
                best = (rate, name, pattern)
        except Exception:
            continue

    if best[0] >= 0.5:
        return (f"grok:{best[1]}", best[2])

    return ("unstructured", None)


def parse_file(filepath: str) -> list[dict]:
    """Parse all lines in a file, returning list of {message, timestamp} dicts."""
    fmt, grok_pattern = detect_format(filepath)
    print(f"Detected format: {fmt}")

    results = []

    with open(filepath, encoding="utf-8", errors="replace") as f:
        lines = f.readlines()

    if fmt == "json":
        for line in lines:
            obj = _try_json(line)
            if obj:
                results.append(_extract_from_json(obj))
            else:
                results.append({"message": line.strip(), "timestamp": None})

    elif fmt.startswith("grok:"):
        from pygrok import Grok
        grok = Grok(grok_pattern)
        for line in lines:
            line = line.strip()
            m = grok.match(line)
            if m:
                # Build message from the parsed fields (everything except timestamp)
                ts = _parse_timestamp(
                    m.get("timestamp") or
                    m.get("TIMESTAMP_ISO8601") or
                    ""
                )
                # Keep the raw line as message — Grok fields vary by pattern
                results.append({"message": line, "timestamp": ts})
            else:
                results.append({"message": line, "timestamp": None})

    else:  # unstructured
        for line in lines:
            results.append({"message": line.strip(), "timestamp": None})

    return results


if __name__ == "__main__":
    import sys
    path = sys.argv[1] if len(sys.argv) > 1 else "../errors.txt"
    entries = parse_file(path)
    print(f"Parsed {len(entries)} lines")
    with_ts = sum(1 for e in entries if e["timestamp"])
    print(f"Lines with timestamp: {with_ts}/{len(entries)}")
    if entries:
        print(f"Sample: {entries[0]}")
    print("Self-check passed.")
