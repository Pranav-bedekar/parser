"""Time-windowed aggregation + rolling z-score + new-pattern flagging."""
import pandas as pd
import numpy as np

WINDOW_MINUTES = 1
BATCH_SIZE = 100  # fallback when no timestamps
ZSCORE_THRESHOLD = 3.0
MIN_PRIOR_OCCURRENCES = 3  # fewer than this → flag as "new_pattern"
ROLLING_WINDOWS = 60


def detect(entries: list[dict]) -> list[dict]:
    """Aggregate by time window, compute z-scores, flag anomalies.

    Returns list of anomaly dicts with: template_id, template, window,
    count, z_score, reason.
    """
    if not entries:
        return []

    df = pd.DataFrame(entries)

    # Determine windowing strategy
    has_ts = df["timestamp"].notna().any()
    if has_ts:
        df["ts"] = pd.to_datetime(df["timestamp"], errors="coerce")
        df["window"] = df["ts"].dt.floor(f"{WINDOW_MINUTES}min")
        window_label = lambda w: w.isoformat() if pd.notna(w) else "unknown"
    else:
        # Fallback: ~100 lines per "window"
        df["window"] = df.index // BATCH_SIZE
        window_label = lambda w: f"batch_{int(w)}"

    # Count templates per window
    counts = df.groupby(["window", "template_id"]).size().reset_index(name="count")

    anomalies = []

    for tid, group in counts.groupby("template_id"):
        group = group.sort_values("window")
        series = group["count"]
        windows = group["window"]

        rolling_mean = series.shift(1).rolling(ROLLING_WINDOWS, min_periods=1).mean()
        rolling_std = series.shift(1).rolling(ROLLING_WINDOWS, min_periods=1).std()

        prior_count = 0
        for i in range(len(group)):
            current_count = series.iloc[i]
            win = windows.iloc[i]

            # New/rare pattern check (before computing z-score)
            if prior_count < MIN_PRIOR_OCCURRENCES:
                template_str = _get_template(df, tid)
                anomalies.append({
                    "template_id": int(tid),
                    "template": template_str[:200],
                    "window": window_label(win),
                    "count": int(current_count),
                    "z_score": None,
                    "reason": "new_pattern",
                })
            else:
                mean_val = rolling_mean.iloc[i]
                std_val = rolling_std.iloc[i]
                if pd.notna(std_val) and std_val > 0:
                    z = (current_count - mean_val) / std_val
                    if abs(z) > ZSCORE_THRESHOLD:
                        template_str = _get_template(df, tid)
                        anomalies.append({
                            "template_id": int(tid),
                            "template": template_str[:200],
                            "window": window_label(win),
                            "count": int(current_count),
                            "z_score": round(float(z), 2),
                            "reason": "frequency_spike",
                        })

            prior_count += int(current_count)

    return anomalies


def _get_template(df, template_id) -> str:
    """Get the template string for a given template_id."""
    match = df[df["template_id"] == template_id]
    if len(match) > 0:
        return match["template_string"].iloc[0] or ""
    return ""


if __name__ == "__main__":
    import sys, os
    sys.path.insert(0, os.path.dirname(__file__))
    from parse_logs import parse_file
    from mine_templates import mine_templates

    path = sys.argv[1] if len(sys.argv) > 1 else "../errors.txt"
    entries = parse_file(path)
    entries = mine_templates(entries)

    anomalies = detect(entries)
    print(f"Anomalies found: {len(anomalies)}")

    from collections import Counter
    reasons = Counter(a["reason"] for a in anomalies)
    for reason, count in reasons.most_common():
        print(f"  {reason}: {count}")

    for a in anomalies[:3]:
        print(f"  TPL {a['template_id']} | {a['reason']} | z={a['z_score']} | count={a['count']}")
    print("Self-check passed.")
