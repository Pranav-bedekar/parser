"""Orchestrate full pipeline: parse → template → detect → evidence.json."""
import sys
import json
import os

from parse_logs import parse_file
from mine_templates import mine_templates
from detect_anomalies import detect


def run_pipeline(log_paths: list[str]) -> dict:
    """Run the pipeline on one or more log files, return evidence dict."""
    all_entries = []
    for path in log_paths:
        print(f"Parsing: {path}")
        entries = parse_file(path)
        all_entries.extend(entries)

    print(f"Total lines: {len(all_entries)}")

    # Template mining
    all_entries = mine_templates(all_entries)
    unique_templates = len(set(e["template_id"] for e in all_entries))
    print(f"Unique templates: {unique_templates}")

    # Anomaly detection
    anomalies = detect(all_entries)
    print(f"Anomalies found: {len(anomalies)}")

    return {
        "source_files": [os.path.basename(p) for p in log_paths],
        "total_lines_processed": len(all_entries),
        "total_templates_found": unique_templates,
        "anomalies": anomalies,
    }


if __name__ == "__main__":
    paths = sys.argv[1:] if len(sys.argv) > 1 else ["../errors.txt"]
    evidence = run_pipeline(paths)

    output_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "evidence.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(evidence, f, indent=2, default=str, ensure_ascii=False)

    print(f"\nEvidence written to {output_path}")
    print(f"  Files processed: {evidence['source_files']}")
    print(f"  Lines: {evidence['total_lines_processed']}")
    print(f"  Templates: {evidence['total_templates_found']}")
    print(f"  Anomalies: {len(evidence['anomalies'])}")
    print("Pipeline complete.")
