"""Make the files the pii-trace and spy loaders read, from the makers' own downloads.

  python -m opamibench.prepare_sets pii-trace <train.parquet> <out-folder>
  python -m opamibench.prepare_sets spy <checkout> <seed> <out-folder>

The scorer and the loaders are standard library only. These two steps are not: a parquet file and SPY's
generator need third-party packages, imported only here and only when the step runs.

Both steps stop with one line, before any code of the checkout runs and before pyarrow is imported, when
their inputs differ from the sha256 values pinned in public.py (SPY.py and both placeholder files; the
parquet). A missing file stops them the same way.

pii-trace needs pyarrow 14.0.1 or later (CVE-2023-47248). It writes <out-folder>/data/train.jsonl, one conversation per line with the fields
of the parquet (id, turns, spans), each line `json.dumps(row, ensure_ascii=False)`.

spy needs faker, pandas, tqdm and datasets (SPY.py imports them). <checkout> holds SPY.py and
data/*_placeholders.jsonl at the pinned revision. It runs SPY.py's own functions unchanged, once per part,
after seeding Faker as SPY's loader does and Python's `random` module with the same seed (SPY.py shuffles with
`random` and never seeds it, so the seed alone would not give the same files twice). It writes
<out-folder>/<part>.jsonl, one document per line.
"""
import hashlib
import importlib.util
import json
import random
import re
import sys
from pathlib import Path

from opamibench.public import PII_TRACE_PARQUET_SHA256, PYARROW_MIN, SPY_REVISION, SPY_SHA256

PARTS = ('legal_questions', 'medical_consultations')


def sha256_of(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def _is_lfs_pointer(path):
    if path.stat().st_size >= 1024:
        return False
    with open(path, 'rb') as f:
        return f.read(24).startswith(b'version https://git-lfs')


def check_pins(files, what, hint):
    """files is {Path: expected sha256}. Stops with one line on the first missing or different file."""
    for path, expected in files.items():
        if not path.is_file():
            raise SystemExit(f'{what}: {path} not found; {hint}')
        got = sha256_of(path)
        if got != expected:
            lfs = '; it is a Git LFS pointer, run git lfs pull' if _is_lfs_pointer(path) else ''
            raise SystemExit(f'{what}: {path} differs from the pinned file (sha256 {got}, expected {expected}); '
                             f'{hint}{lfs}')


def _version_tuple(v):
    parts = []
    for part in v.split('.')[:3]:
        m = re.match(r'\d+', part)
        parts.append(int(m.group()) if m else 0)
    return tuple(parts + [0] * (3 - len(parts)))


def pii_trace(parquet, out):
    check_pins({Path(parquet): PII_TRACE_PARQUET_SHA256}, 'pii-trace',
               'download data/train.parquet at revision 1c3eb67bbd43e8571b4433a9d3d76271f9970eb9')
    import pyarrow
    if _version_tuple(pyarrow.__version__) < PYARROW_MIN:
        raise SystemExit(f'pii-trace: pyarrow {pyarrow.__version__} is older than '
                         f'{".".join(map(str, PYARROW_MIN))} (CVE-2023-47248); install pyarrow>=14.0.1')
    import pyarrow.parquet as pq
    path = Path(out) / 'data' / 'train.jsonl'
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        for row in pq.read_table(parquet).to_pylist():
            f.write(json.dumps(row, ensure_ascii=False) + '\n')
    return [path]


def spy(checkout, seed, out):
    checkout, out = Path(checkout), Path(out)
    check_pins({checkout / name: h for name, h in SPY_SHA256.items()}, 'spy',
               f'check out SPY at commit {SPY_REVISION}')
    print(f'spy: running SPY.py from {checkout} (commit {SPY_REVISION})', file=sys.stderr)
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
