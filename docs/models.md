# Model catalog

`models.yml` lists the models and effort levels approved for agent dispatch, along with benchmark figures from [Artificial Analysis](https://artificialanalysis.ai) and a `pareto` flag computed across the catalog.

## Refresh policy

Whenever you add, replace, or update a model in `models.yml`, refresh every model in the file to the current Artificial Analysis numbers and update the Intelligence Index version in the `models.yml` header comment. Artificial Analysis periodically bumps the Intelligence Index version and continuously updates inference speed and task cost, so mixing snapshots from different dates or index versions skews `pareto` comparisons.

## Source and fields

Each model's numbers come from its Artificial Analysis release page at `https://artificialanalysis.ai/models/<slug>`, which groups per-effort results in three summary charts:

| `models.yml` field | Artificial Analysis chart | Rounding / format |
| --- | --- | --- |
| `intelligence-index` | **Intelligence** (Artificial Analysis Intelligence Index) | Whole integer shown on the chart (`displayValue`), for example `62` |
| `usd-cost-per-task` | **Cost per Task** (weighted average USD per Intelligence Index task) | Two decimals shown on the chart without `$`, for example `2.74` |
| `time-per-task-min` | **Time per Task** (inference minutes per Intelligence Index task) | One decimal shown on the chart, for example `5.6` |

Each chart bar's label ends with the effort in parentheses, such as `GPT-6.3 Astra (high)`. Record `null` when Artificial Analysis publishes no Time per Task value for an effort.

### Catalog slug mapping

| `models.yml` model | Artificial Analysis slug | Efforts recorded |
| --- | --- | --- |
| `fable-5.2` | `claude-fable-5-2` | `xhigh`, `high`, `medium` |
| `gpt-6.3-astra` | `gpt-6-3-astra` | `xhigh`, `high`, `medium`, `low` |
| `opus-5.6` | `claude-opus-5-6` | `xhigh`, `high`, `medium` |
| `sonnet-5.6` | `claude-sonnet-5-6` | `xhigh`, `high`, `medium` |
| `gpt-6.2-sol` | `gpt-6-2-sol` | `xhigh`, `high`, `medium` |
| `gpt-6.1-terra` | `gpt-6-1-terra` | `xhigh`, `high`, `medium` |
| `grok-4.7` | `grok-4-7` | `high` |
| `gemini-4-neon` | `gemini-4-neon` | `high`, `medium` |

Record efforts in descending order. Most models use the band between their lowest and highest efforts (`medium`, `high`, `xhigh`, or the middle two for `gemini-4-neon`), omitting `low`, `max`, `non-reasoning`, and `persistent`; `gpt-6.3-astra` also includes `low`.

## Fetching current numbers

You can read the three charts directly in a browser at `https://artificialanalysis.ai/models/<slug>`, or pull the exact chart payloads from the server-rendered HTML with the Python standard library:

```sh
python3 - <<'EOF'
import json, re, urllib.request

CATALOG = [
    ("fable-5.2", "claude-fable-5-2", ["xhigh", "high", "medium"]),
    ("gpt-6.3-astra", "gpt-6-3-astra", ["xhigh", "high", "medium", "low"]),
    ("opus-5.6", "claude-opus-5-6", ["xhigh", "high", "medium"]),
    ("sonnet-5.6", "claude-sonnet-5-6", ["xhigh", "high", "medium"]),
    ("gpt-6.2-sol", "gpt-6-2-sol", ["xhigh", "high", "medium"]),
    ("gpt-6.1-terra", "gpt-6-1-terra", ["xhigh", "high", "medium"]),
    ("grok-4.7", "grok-4-7", ["high"]),
    ("gemini-4-neon", "gemini-4-neon", ["high", "medium"]),
]

CHARTS = {
    "intelligence-index": '"children":"Intelligence"',
    "time-per-task-min": '"children":"Time per Task"',
    "usd-cost-per-task": '"children":"Cost per Task"',
}

def extract_array(text, start):
    depth, in_str, esc = 0, False, False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
        elif ch == '"':
            in_str = True
        elif ch == "[":
            depth += 1
        elif ch == "]":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : i + 1])
    raise ValueError("unterminated array")

rows = []
for model, slug, efforts in CATALOG:
    req = urllib.request.Request(
        f"https://artificialanalysis.ai/models/{slug}",
        headers={"User-Agent": "Mozilla/5.0"},
    )
    unesc = urllib.request.urlopen(req, timeout=20).read().decode("utf-8", "replace").replace('\\"', '"')
    ver = re.search(r"Intelligence Index (v[0-9.]+)", unesc)
    metrics = {}
    for field, marker in CHARTS.items():
        pos = unesc.index(marker)
        data_pos = unesc.index('"data":[', pos) + len('"data":')
        for item in extract_array(unesc, data_pos):
            if item.get("hoverGroup") != slug:
                continue
            m = re.search(r"\(([^)]+)\)$", item["label"])
            if m:
                metrics.setdefault(m.group(1).lower(), {})[field] = item["displayValue"].lstrip("$").rstrip("*")
    print(f"# {model} ({slug}, {ver.group(1) if ver else 'unknown'})")
    for effort in efforts:
        d = metrics[effort]
        rows.append((model, effort, float(d["usd-cost-per-task"]), int(d["intelligence-index"])))
        print(f"  {effort:6s}  usd={d['usd-cost-per-task']}  index={d['intelligence-index']}  time={d.get('time-per-task-min', 'null')}")

print("\n# Pareto frontier")
for model, effort, cost, score in sorted(rows, key=lambda r: (r[2], -r[3])):
    pareto = not any(c < cost and s >= score for _, _, c, s in rows)
    print(f"  pareto={str(pareto).lower():5s}  usd={cost:5.2f}  index={score:2d}  {model} ({effort})")
EOF
```

If Artificial Analysis changes its page markup and a marker is not found, open the page in a browser and read the **Intelligence**, **Cost per Task**, and **Time per Task** charts manually, then update the markers above.

## Computing `pareto`

An effort entry has `pareto: true` when no strictly cheaper entry in `models.yml` has an equal or higher `intelligence-index`:

```text
pareto(entry) = not any(other.usd-cost-per-task < entry.usd-cost-per-task
                        and other.intelligence-index >= entry.intelligence-index
                        for other in all_entries)
```

Evaluate `pareto` using the rounded values recorded in `models.yml`, across every model and effort entry in the file. Keep existing `complexity` and `risk` dispatch tags intact unless the dispatch policy itself is being changed.

## Checking `models.yml`

After updating `models.yml`, lint the YAML and verify every `pareto` flag matches the recorded numbers:

```sh
ryl check models.yml
/usr/bin/python3 - <<'EOF'
import yaml

data = yaml.safe_load(open("models.yml"))
rows = [
    (m["model"], e["effort"], e["usd-cost-per-task"], e["intelligence-index"], e["pareto"])
    for m in data
    for e in m["efforts"]
]
for model, effort, cost, score, pareto in rows:
    expected = not any(c < cost and s >= score for _, _, c, s, _ in rows)
    assert pareto == expected, f"{model} ({effort}): got {pareto}, expected {expected}"
print(f"OK: {len(data)} models, {len(rows)} effort entries")
EOF
```
