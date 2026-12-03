# Contributing

We review every pull request before merging. We may decline outputs we are not allowed to publish.

## Output format

One JSON line per document: `{"set": ..., "id": ..., "spans": [[start, end], ...]}`. Offsets are Python string indexes (Unicode code points), end excluded.

Run and score your own tool as in the README section "Your own tool":

```bash
PYTHONPATH=. python -m opamibench run mytool:predict -o runs/mytool.jsonl
python -m opamibench score runs/mytool.jsonl
```

The court sets `legal128` and `echr_judgments_120` need `python -m opamibench fetch-court` before a run (see the README).

## Adding a tool on the nine sets

The pull request adds:

- `predictions/<name>.jsonl`
- the regenerated `results/published.json`: `python -m opamibench score predictions/*.jsonl --json results/published.json`
- settings in `opamibench/systems.json`, if the tool can be run again

We update the README tables ourselves if we publish. Do not edit them in the pull request.

## Adding a tool on the public sets

Download the set as in the README section "Run the public test sets", then score:

```bash
python -m opamibench score --public <set-id> --data "$DATA" <files>
```

The pull request adds `predictions/public/<set-id>/<name>.jsonl` and an entry for it in `results/public-sets.json`, like the others.

## What to state in the pull request

- The tool version and the run date.
- The licence under which the outputs may be published, and any credit line the maker needs.

We make no blanket licence claim for `predictions/`. Some files have their own terms.

## Corrections

Open an issue with the set, id and offsets, or the file and line. A label fix touches `data/` and `data/SHA256SUMS`, and we rescore before merging.

## Before you open a pull request

Run `python -m unittest discover tests`. It passes only with the results rows above in place. Do not commit secrets. For security, licence or data problems, see [SECURITY.md](SECURITY.md).
