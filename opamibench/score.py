"""OpamiBench scorer: character spans, half-open Unicode code-point offsets.

This is the scorer that produced the published OpamiBench numbers, unchanged in
its counting rules:

- fully hidden: a gold span counts only if every one of its characters is masked;
- any overlap: a gold span counts if at least one of its characters is masked;
- character precision: masked characters that are gold, over all masked characters;
- false-positive characters per 1,000 characters of text;
- clean-document false-positive rate: share of clean controls (documents with
  no private data at all) where the system masked anything.

Documents with complete_labels false (ai4p128) mark only some of their private
details, so a masked character outside the labels may still be private. They
count for fully hidden and any overlap, never for precision or false positives.

Types are ignored: a span hidden under the wrong label still counts as hidden.
Predicted spans are merged before counting, so overlapping predictions never
double count. Documents a system skipped are left out and counted, never scored
as empty.
"""
import json
from collections import Counter, defaultdict
from pathlib import Path

from . import hudoc

DATA = Path(__file__).resolve().parent.parent / 'data'
SETS = ('gen_multi_a', 'gen_multi_b', 'gen_multi_c', 'gen_en_es_fr_pt_230', 'gen_en_es_fr_pt_96', 'clean16',
        'ai4p128', 'legal128', 'echr_judgments_120')
METRICS = ('fully_hidden_share', 'any_overlap_found_share', 'character_mask_precision',
           'false_positive_characters_per_1000', 'clean_document_false_positive_rate')
FIELDS = ('n_docs', 'n_chars', 'gold_spans', 'fully_hidden', 'any_overlap', 'precision_docs',
          'precision_chars', 'char_tp', 'char_fp', 'char_fn', 'clean_docs', 'clean_fp_docs')


def intervals(values, length):
    out = []
    for span in values:
        if (len(span) != 2 or any(type(x) is not int for x in span)
                or not 0 <= span[0] < span[1] <= length):
            raise ValueError(f'invalid span {span!r} for text of length {length}')
        out.append(tuple(span))
    return out


def union(values):
    merged = []
    for a, b in sorted(values):
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def overlap(left, right):
    i = j = total = 0
    while i < len(left) and j < len(right):
        a, b = left[i]; c, d = right[j]
        total += max(0, min(b, d) - max(a, c))
        if b < d:
            i += 1
        else:
            j += 1
    return total


def count(length, gold, masked, clean_control=False, complete_labels=True):
    """Counts for one document. gold: list of (start, end); masked: predicted spans."""
    mentions = intervals(gold, length)
    prediction = union(intervals(masked, length))
    truth = union(mentions)
    tp = overlap(truth, prediction)
    k = int(complete_labels)  # partial labels: no character counts
    return Counter(
        n_docs=1, n_chars=length, gold_spans=len(mentions),
        fully_hidden=sum(overlap([m], prediction) == m[1] - m[0] for m in mentions),
        any_overlap=sum(overlap([m], prediction) > 0 for m in mentions),
        precision_docs=k, precision_chars=k * length,
        char_tp=k * tp, char_fp=k * (sum(b - a for a, b in prediction) - tp),
        char_fn=k * (sum(b - a for a, b in truth) - tp),
        clean_docs=int(clean_control), clean_fp_docs=int(clean_control and bool(prediction)))


def summary(c):
    ratio = lambda a, b: a / b if b else None
    return dict(zip(METRICS, (
        ratio(c['fully_hidden'], c['gold_spans']), ratio(c['any_overlap'], c['gold_spans']),
        ratio(c['char_tp'], c['char_tp'] + c['char_fp']),
        ratio(1000 * c['char_fp'], c['precision_chars']),
        ratio(c['clean_fp_docs'], c['clean_docs']))))


def load_data(sets=SETS):
    """Rows by (set, id). The court sets ship without text: their rows get the text from
    data/hudoc/<set>.jsonl when python -m opamibench fetch-court has written it."""
    docs = {}
    for name in sets:
        with (DATA / f'{name}.jsonl').open(encoding='utf-8') as f:
            rows = [json.loads(line) for line in f]
        if name in hudoc.COURT_SETS:
            rows = hudoc.merge_fetched(name, rows, DATA / 'hudoc' / f'{name}.jsonl')
        for r in rows:
            docs[(name, r['id'])] = r
    return docs


EXPECTED_LINE = 'each line is one JSON object: {"set": ..., "id": ..., "spans": [[start, end], ...]}'


def read_predictions(path):
    """JSONL rows: {"set", "id", "spans": [[start, end], ...]} or {"set", "id", "skipped": "<reason>"}.

    Raises ValueError '<path>:<line>: ...' on the first line that cannot be used."""
    preds = {}
    with open(path, encoding='utf-8', errors='surrogateescape') as f:
        for n, line in enumerate(f, 1):
            if not line.strip():
                continue
            try:
                line.encode('utf-8')  # bytes that are not UTF-8 arrive as lone surrogates
            except UnicodeEncodeError:
                raise ValueError(f'{path}:{n}: this line is not UTF-8 text') from None
            try:
                r = json.loads(line)
            except (ValueError, RecursionError) as e:  # also a number too long or brackets too deep for Python
                why = f'{e.msg}, column {e.colno}' if isinstance(e, json.JSONDecodeError) else e
                raise ValueError(f'{path}:{n}: this line cannot be read as JSON ({why}); {EXPECTED_LINE}') from None
            if not isinstance(r, dict) or 'set' not in r or 'id' not in r:
                raise ValueError(f'{path}:{n}: this line is not an object with "set" and "id"; {EXPECTED_LINE}')
            key = (r['set'], r['id'])
            if any(isinstance(x, (list, dict)) for x in key):
                raise ValueError(f'{path}:{n}: "set" and "id" must not be a list or an object')
            if key in preds:
                raise ValueError(f'{path}:{n}: duplicate prediction for {key}')
            preds[key] = r
    return preds


def check_predictions(path, preds, docs, what='OpamiBench document'):
    """Stop with a clear message on rows for unknown documents, then on the first bad span."""
    unknown = [k for k in preds if k not in docs]
    if unknown:
        s, i = min(unknown, key=repr)
        raise ValueError(f'{path}: {len(unknown)} predictions match no {what}, '
                         f'e.g. set {s!r}, id {i!r}')
    for (s, i), row in preds.items():
        if 'spans' not in row:
            continue
        doc = docs[(s, i)]
        length = len(doc['text']) if 'text' in doc else doc['text_length']
        spans = row['spans']
        bad = None
        if not isinstance(spans, list):
            bad = spans
        else:
            for span in spans:
                if not (isinstance(span, list) and len(span) == 2
                        and all(type(x) is int for x in span) and 0 <= span[0] < span[1] <= length):
                    bad = span
                    break
            else:
                continue
        raise ValueError(f'{path}: bad span {bad!r} in set {s!r}, id {i!r}: a span is [start, end], '
                         f'two ints with 0 <= start < end <= {length}')


def score(preds, docs):
    """Returns rows per set and language group (all / en / other), plus pooled rows.

    A set or group is "complete" only when every document has a prediction.
    Pooled rows sum counts over the sets; they are "partial" when any set is.
    """
    unknown = set(preds) - set(docs)
    if unknown:
        raise ValueError(f'{len(unknown)} predictions match no document, e.g. {sorted(unknown)[0]}')
    present = {s for s, _ in preds}  # score only the sets this file covers
    docs = {k: d for k, d in docs.items() if k[0] in present}
    counts, expected, skipped = defaultdict(Counter), Counter(), Counter()
    for key, doc in docs.items():
        groups = ('all', 'en' if doc['lang'] == 'en' else 'other')
        for g in groups:
            expected[(doc['set'], g)] += 1
        p = preds.get(key)
        if p is None or 'spans' not in p:
            for g in groups:
                skipped[(doc['set'], g)] += 1
            continue
        length = len(doc['text']) if 'text' in doc else doc['text_length']
        c = count(length, [(s['start'], s['end']) for s in doc['gold']],
                  [tuple(s[:2]) for s in p['spans']], doc['clean_control'], doc['complete_labels'])
        for g in groups:
            counts[(doc['set'], g)] += c
    rows = []
    for (name, g), n in sorted(expected.items()):
        c = counts[(name, g)]
        rows.append({'set': name, 'language_group': g, 'n_docs': c['n_docs'], 'expected_docs': n,
                     'status': 'complete' if not skipped[(name, g)] else 'partial',
                     **summary(c), 'counts': {k: c[k] for k in FIELDS}})
    for g in ('all', 'en', 'other'):
        group = [r for r in rows if r['language_group'] == g]
        if group:
            total = sum((Counter(r['counts']) for r in group), Counter())
            done = all(r['status'] == 'complete' for r in group)
            rows.append({'set': 'pooled', 'language_group': g, 'n_docs': total['n_docs'],
                         'expected_docs': sum(r['expected_docs'] for r in group),
                         'status': 'complete' if done else 'partial', **summary(total),
                         'counts': {k: total[k] for k in FIELDS}})
    return rows
