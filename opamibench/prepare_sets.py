"""Make the files the pii-trace and spy loaders read, from the makers' own downloads.

  python -m opamibench.prepare_sets pii-trace <train.parquet> <out-folder>
  python -m opamibench.prepare_sets spy <checkout> <seed> <out-folder>

The scorer and the loaders are standard library only. These two steps are not: a parquet file and SPY's
generator need third-party packages, imported only here and only when the step runs.

pii-trace needs pyarrow. It writes <out-folder>/data/train.jsonl, one conversation per line with the fields
of the parquet (id, turns, spans), each line `json.dumps(row, ensure_ascii=False)`.

spy needs faker, pandas, tqdm and datasets (SPY.py imports them). <checkout> holds SPY.py and
data/*_placeholders.jsonl at the pinned revision. It runs SPY.py's own functions unchanged, once per part,
after seeding Faker as SPY's loader does and Python's `random` module with the same seed (SPY.py shuffles with
`random` and never seeds it, so the seed alone would not give the same files twice). It writes
<out-folder>/<part>.jsonl, one document per line.
"""
import importlib.util
import json
import random
import sys
from pathlib import Path

PARTS = ('legal_questions', 'medical_consultations')


def pii_trace(parquet, out):
    import pyarrow.parquet as pq
    path = Path(out) / 'data' / 'train.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        for row in pq.read_table(parquet).to_pylist():
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return [path]


def spy(checkout, seed, out):
    checkout, out = Path(checkout), Path(out)
    module = importlib.util.spec_from_file_location('spy_script', checkout / 'SPY.py')
    script = importlib.util.module_from_spec(module)
    module.loader.exec_module(script)
    out.mkdir(parents=True, exist_ok=True)
    paths = []
    for part in PARTS:
        script.Faker.seed(seed)
        random.seed(seed)
        df = script.pd.read_json(checkout / 'data' / f'{part}_placeholders.jsonl', lines=True)
        df = script.replace_placeholders_with_entities(df, script.generate_profiles(script.PII_ENT_FUNCS, len(df)))
        df = script.map_ent_tags_to_labels(df, script._ENT_TAGS)
        paths.append(out / f'{part}.jsonl')
        with open(paths[-1], 'w', encoding='utf-8', newline='\n') as f:
            for _, row in df.iterrows():
                f.write(json.dumps(row.to_dict(), ensure_ascii=False) + '\n')
    return paths


def main(argv):
    if len(argv) == 3 and argv[0] == 'pii-trace':
        paths = pii_trace(argv[1], argv[2])
    elif len(argv) == 4 and argv[0] == 'spy':
        paths = spy(argv[1], int(argv[2]), argv[3])
    else:
        raise SystemExit(__doc__)
    for p in paths:
        print(p)


if __name__ == '__main__':
    main(sys.argv[1:])
