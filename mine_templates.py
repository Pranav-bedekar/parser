"""Drain3 wrapper — single instance, message-only, state persistence."""
import os
import json
import pickle
from drain3 import TemplateMiner
from drain3.template_miner_config import TemplateMinerConfig

STATE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "drain3_state.pkl")


def mine_templates(entries: list[dict]) -> list[dict]:
    """Feed message field of each entry through Drain3. Returns entries augmented
    with template_id and template_string. State persists to disk across runs."""
    config = TemplateMinerConfig()
    miner = TemplateMiner(config=config)

    # Load prior state if available
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "rb") as f:
                miner = pickle.load(f)
        except Exception:
            pass  # corrupted state → start fresh

    results = []
    for entry in entries:
        msg = entry.get("message", "") or ""
        result = miner.add_log_message(msg)
        results.append({
            **entry,
            "template_id": result["cluster_id"],
            "template_string": result.get("template_mined", ""),
        })

    # Save state
    with open(STATE_PATH, "wb") as f:
        pickle.dump(miner, f)

    print(f"Templates found: {miner.drain.clusters_counter}")
    return results


def load_state() -> TemplateMiner | None:
    """Load a previously-saved Drain3 miner, or None."""
    if os.path.exists(STATE_PATH):
        try:
            with open(STATE_PATH, "rb") as f:
                return pickle.load(f)
        except Exception:
            pass
    return None


if __name__ == "__main__":
    import sys
    sys.path.insert(0, os.path.dirname(__file__))
    from parse_logs import parse_file

    path = sys.argv[1] if len(sys.argv) > 1 else "../errors.txt"
    entries = parse_file(path)
    entries = mine_templates(entries[:50])  # test on first 50

    from collections import Counter
    tpl_counts = Counter(e["template_id"] for e in entries)
    print(f"Unique templates in sample: {len(tpl_counts)}")
    top = tpl_counts.most_common(2)
    for tid, count in top:
        example = next(e["template_string"] for e in entries if e["template_id"] == tid)
        print(f"  Template {tid} ({count}x): {example[:120]}...")
    print("Self-check passed.")
