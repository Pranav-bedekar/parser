# Log-to-Evidence Pipeline (Prototype)

## What this does (non-technical)

You have a file full of server logs — thousands of lines of timestamps, error messages, IP addresses, and request URLs. Most of it is repetitive noise. Somewhere in there, something unusual happened: a spike in errors, a new kind of attack, a pattern that wasn't there yesterday.

This tool reads your log file, **figures out what format it's in**, finds the repeating patterns, and tells you **which patterns are acting unusual right now** — all in a single-page JSON report.

**Input:** A log file (any of these formats):
- Apache/Nginx web server logs
- JSON logs (applications, cloud services)
- Syslog (Linux system logs)
- Plain unstructured text

**Output:** `evidence.json` — a short report listing only the anomalies it found.

**Think of it like this:** Instead of an analyst reading 10,000 log lines looking for the 3 unusual ones, this tool reads all 10,000 and hands the analyst a Post-it note with just those 3.

---

## How it works (the 10-second version)

```
log file  →  [detect format]  →  [find patterns]  →  [flag anomalies]  →  evidence.json
```

1. **Detect format** — reads the first 50 lines, tries JSON, then Apache, then Syslog. Figures out what kind of file it's looking at.
2. **Find patterns** — groups similar log lines together. "User bob logged in from 10.0.0.1" and "User alice logged in from 192.168.1.5" become the same template: `User <*> logged in from <*>`.
3. **Flag anomalies** — watches each pattern over time. If a pattern normally appears 5 times per minute but suddenly appears 200 times, it flags it. If a brand new pattern never seen before shows up, it flags that too.
4. **Output** — writes a clean JSON file with just the anomalies.

---

## How it works (technical)

### Step 1: Format detection (`parse_logs.py`)

Samples the first 50 lines and tries each parser:

| Attempt | Method | Success condition |
|---------|--------|-------------------|
| 1. JSON | `json.loads()` on each line | >50% of sample parse as valid JSON |
| 2. Grok | `pygrok` with `%{COMBINEDAPACHELOG}`, `%{COMMONAPACHELOG}`, `%{SYSLOGLINE}` | Highest match rate, must be ≥50% |
| 3. Unstructured | Treats each line as raw text | Fallback (always succeeds) |

For JSON logs, it searches for known `message` keys (`message`, `msg`, `log`, `text`, `body`, `content`) and `timestamp` keys (`timestamp`, `time`, `@timestamp`, `datetime`, `created_at`). Unix timestamps (seconds or milliseconds) and ISO 8601 strings are both handled.

For Grok-matched logs, the raw line is kept as the message, and any captured `timestamp` field is parsed.

Every line produces: `{"message": "...", "timestamp": "..."}` or `{"message": "...", "timestamp": null}`.

### Step 2: Template mining (`mine_templates.py`)

Uses **Drain3** — a fixed-depth parse tree algorithm that clusters log messages by structure.

**The algorithm in brief:**

1. **Tokenize** the message string into tokens (split on whitespace and punctuation)
2. **Walk the tree** — first 4 tokens determine which branch the message follows (the `drain_depth` parameter)
3. **Similarity match** — at the leaf node, compare the remaining tokens against existing templates. If ≥40% match (`drain_sim_th`), the message joins that template group
4. **Mask variables** — positions where messages in the same group differ get replaced with `<*>`

```
Input:  "User bob logged in from 10.0.0.1"
Input:  "User alice logged in from 192.168.1.5"
Output: "User <*> logged in from <*>"
```

Only the `message` field is fed into Drain3 — never the full raw line with metadata. This keeps templates focused on the actual log content.

**State persistence:** The Drain3 instance is pickled to `drain3_state.pkl` after each run. On the next run, it loads the previous state — templates accumulate across executions. Without this, every template would appear "new" on every run.

### Step 3: Anomaly detection (`detect_anomalies.py`)

Two independent checks, both operating on 1-minute time windows:

**Check A — Frequency spike (z-score)**

For each template, across all windows:

```
z_score = (current_count - rolling_mean) / rolling_std
```

- `current_count` = how many times this template appeared in this window
- `rolling_mean` = average count across the previous 60 windows
- `rolling_std` = standard deviation across the previous 60 windows

If `|z_score| > 3`, the template is flagged. A z-score of 3 means the current frequency is **3 standard deviations above normal** — roughly a 0.3% probability if the data were normally distributed.

The rolling mean and std use `.shift(1)` to exclude the current window from the baseline (prevents the spike from inflating its own baseline).

**Check B — New/rare pattern**

If a template has fewer than 3 total prior occurrences before the current window, it's flagged as a `new_pattern` anomaly regardless of z-score. A new attack signature appearing is inherently suspicious.

**Fallback when timestamps are missing:** If no lines have parsed timestamps, the pipeline falls back to fixed-size batches of ~100 lines as "windows."

### Step 4: Output (`main.py` → `evidence.json`)

```json
{
  "source_files": ["errors.txt"],
  "total_lines_processed": 584,
  "total_templates_found": 5,
  "anomalies": [
    {
      "template_id": 1,
      "template": "<*> - - <*> +0330] \"GET /index.php?...wget <*> -O <*>...",
      "window": "2019-01-22T13:24:00+03:30",
      "count": 6,
      "z_score": 3.33,
      "reason": "frequency_spike"
    },
    {
      "template_id": 4,
      "template": "<*> - - <*> +0330] \"GET /index.php?...wget <*> -O thonkphp...",
      "window": "2019-01-22T14:17:00+03:30",
      "count": 2,
      "z_score": null,
      "reason": "new_pattern"
    }
  ]
}
```

| Field | Meaning |
|-------|---------|
| `source_files` | Which log files were processed |
| `total_lines_processed` | How many log lines were read |
| `total_templates_found` | How many distinct patterns Drain3 discovered |
| `anomalies[].template_id` | Which template group is anomalous |
| `anomalies[].template` | The Drain3-masked pattern (with `<*>` for variable parts) |
| `anomalies[].window` | The time window where the anomaly occurred |
| `anomalies[].count` | How many times the template appeared in that window |
| `anomalies[].z_score` | How many standard deviations above normal (`null` for new patterns) |
| `anomalies[].reason` | `"frequency_spike"` or `"new_pattern"` |

---

## Files

| File | Role | Key library |
|------|------|-------------|
| `parse_logs.py` | Format detection + field extraction | `pygrok`, `json` |
| `mine_templates.py` | Drain3 template mining + state persistence | `drain3` |
| `detect_anomalies.py` | Time-windowed aggregation + z-score + new-pattern flagging | `pandas`, `numpy` |
| `main.py` | Orchestrator — chains all 3 steps, writes `evidence.json` | (all of the above) |

---

## Running it

```bash
# 1. Install dependencies (one time)
pip install drain3 pandas numpy pygrok

# 2. Run on a log file
cd E:\Hackathon\ML\try2
python main.py path/to/logfile.log

# 3. Or run on multiple files
python main.py access.log error.log syslog.txt

# 4. Check the output
cat evidence.json
```

---

## Design decisions (for the hackathon)

| Decision | Why |
|----------|-----|
| Format auto-detection instead of config | User shouldn't have to specify what kind of logs they have |
| Drain3 over regex-heavy parsing | Same algorithm handles JSON, Apache, syslog, and unstructured — no per-format template rules needed |
| Z-score over ML models | Interpretable, no training data needed, works on small datasets |
| Pickle for state persistence | Simplest possible persistence — one file, no database |
| ~290 lines total across 4 files | Prototype, not a production system. Each file is readable in one sitting |
| No IP clustering, no metadata schema | Out of scope for this prototype — just log anomalies |

---

## Example: real output from sample data

Processing 584 malicious web-server log lines from a 4.5-day period:

```
Detected format: grok:COMBINEDAPACHELOG
Total lines: 584
Unique templates: 5
Anomalies found: 10
```

- **Template 1** (ThinkPHP RCE exploit) flagged in 5 windows — one `new_pattern` when it first appeared, then four `frequency_spike` events with z-scores up to 7.62
- **Templates 2-3** (binary scanners) flagged as `new_pattern` — had never been seen before
- **Template 4** (ThinkPHP variant with different payload) flagged as `new_pattern`
- **Template 5** (TLS probe) flagged as `new_pattern`
