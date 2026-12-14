"""export-hf: write the results-only Hugging Face dataset folder (four JSONL files and a card).

Only figures go out: the rows of results/public-sets.json, public-reported.json,
public-breakdown.json and published.json. No model, no set text, no gold labels and no predictions.
"""
import json
from pathlib import Path

from . import public

ROOT = Path(__file__).resolve().parent.parent
RESULTS = ROOT / 'results'
OPAMI = 'Opami'
FILES = ('README.md', 'breakdown.jsonl', 'public_sets.jsonl', 'published.jsonl', 'reported.jsonl')
FORBIDDEN_KEYS = ('text', 'gold', 'spans')


def _load(name):
    return json.loads((RESULTS / name).read_text(encoding='utf-8'))


def public_sets_rows(data):
    rows = []
    for set_id, per_system in data['results'].items():
        for system, e in per_system.items():
            rows.append({'set': set_id, 'system': system, 'run_by': e['run_by'],
                         'fully_hidden': e['fully_hidden'], 'precision': e['precision'],
                         'precision_kind': e['precision_kind'], 'run_date': e['run_date'],
                         'rerunnable': e['rerunnable'], 'source': e['source'], 'note': e['note']})
    return rows


def reported_rows(data):
    return [{'set': set_id, 'system': r['system'], 'metric': r['metric'], 'value': r['value'],
             'source_url': r['source_url'], 'run_by': r['run_by']}
            for set_id, rows in data['reported'].items() for r in rows]


def breakdown_rows(data, sets):
    out = []
    for r in data['rows']:
        entry = sets['results'].get(r['set'], {}).get(r['system'])
        if entry is None:
            raise SystemExit(f"breakdown row {r['set']}/{r['system']} has no entry in results/public-sets.json")
        out.append({'set': r['set'], 'system': r['system'], 'run_by': entry['run_by'],
                    **{k: v for k, v in r.items() if k not in ('set', 'system')}})
    return out


def published_rows(data):
    rows = []
    for system, per in data.items():
        for r in per:
            flat = {k: v for k, v in r.items() if k not in ('set', 'counts')}
            rows.append({'set': r['set'], 'system': system, 'run_by': OPAMI, **flat, **r.get('counts', {})})
    return rows


# Licence text for sets whose maker line in PUBLIC_SETS gives none, as the dataset page states it.
LICENCE_NOTES = {
    'redact': 'licence "other" on its dataset page: the REDACT Dataset Terms '
              '(https://github.com/guneeshvats/REDACT-PII-Benchmark/blob/main/DATASET_TERMS.md); '
              'access is gated and needs agreeing to those terms',
    'tonic-privacybench': 'CC BY 4.0 on its dataset page',
}


def card(counts):
    sets = ''.join(f"- `{k}`: {v['maker']}" + (f"; {LICENCE_NOTES[k]}" if k in LICENCE_NOTES else '')
                   + f" ({v['url']})\n"
                   for k, v in public.PUBLIC_SETS.items() if k != 'piibench')
    return f"""---
license: cc-by-4.0
pretty_name: OpamiBench results
language:
- en
- multilingual
task_categories:
- token-classification
tags:
- pii
- redaction
- benchmark
- privacy
configs:
- config_name: public_sets
  data_files: public_sets.jsonl
- config_name: reported
  data_files: reported.jsonl
- config_name: breakdown
  data_files: breakdown.jsonl
- config_name: published
  data_files: published.jsonl
---

# OpamiBench results

Scores of tools that find and hide private data in text, from [OpamiBench](https://github.com/opamiai/opamibench). Figures only.

## Files

| File | Rows | One row per |
|---|---|---|
| `public_sets.jsonl` | {counts['public_sets']} | set and system, scored on other people's public test sets |
| `reported.jsonl` | {counts['reported']} | set, system and metric, as the set's makers reported them |
| `breakdown.jsonl` | {counts['breakdown']} | set, system and group (all, language or ID type), with raw counts |
| `published.jsonl` | {counts['published']} | OpamiBench set, language group and system, with raw counts |

Every row has `run_by`: who ran the system. In `published.jsonl` it is always `Opami`. Rows in `reported.jsonl` keep the makers' name in `run_by` and are never merged with our rows.

## Sources and licences

The figures are CC BY 4.0. Credit "OpamiBench, Opami". The test sets behind them keep their own licences:

{sets}- OpamiBench's nine sets: CC BY 4.0, except `ai4p128` (Ai Suisse SA, from AI4Privacy pii-masking-micro-100k, CC BY 4.0) and the two court sets (c) ECHR-CEDH, from HUDOC.

## Rescore it yourself

Clone https://github.com/opamiai/opamibench and run `python -m opamibench score predictions/*.jsonl`. The README there explains how to run a tool again and compare.

## What is not here

No model, no set text, no gold labels and no predictions. Only the figures above.
"""


def export_hf(out):
    out = Path(out)
    if out.exists() and (not out.is_dir() or any(out.iterdir())):
        raise SystemExit(f'{out} exists and is not empty; give a new or empty folder')
    sets = _load('public-sets.json')
    files = {'public_sets.jsonl': public_sets_rows(sets),
             'reported.jsonl': reported_rows(_load('public-reported.json')),
             'breakdown.jsonl': breakdown_rows(_load('public-breakdown.json'), sets),
             'published.jsonl': published_rows(_load('published.json'))}
    for rows in files.values():
        for r in rows:
            bad = [k for k in FORBIDDEN_KEYS if k in r]
            if bad or not r.get('run_by'):
                raise SystemExit(f'row {r.get("set")}/{r.get("system")} has a forbidden key or no run_by; nothing written')
    out.mkdir(parents=True, exist_ok=True)
    for name, rows in files.items():
        (out / name).write_text(''.join(json.dumps(r, ensure_ascii=False) + '\n' for r in rows), encoding='utf-8')
    (out / 'README.md').write_text(card({n[:-6]: len(r) for n, r in files.items()}), encoding='utf-8')
    print(f'wrote {out} ({", ".join(f"{n} {len(r)} rows" for n, r in files.items())})')
