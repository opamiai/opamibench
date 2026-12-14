"""opamibench command line.

  python -m opamibench run <system> -o predictions/<system>.jsonl [--sets ...] [--limit N]
  python -m opamibench score predictions/*.jsonl [--json results.json] [--sets ...] [--lang en]
  python -m opamibench fetch-court [--sets legal128 echr_judgments_120] [--cache DIR]
  python -m opamibench export-hf <dir>

legal128 and echr_judgments_120 ship without their texts; fetch-court rebuilds them from HUDOC
into data/hudoc/. Scoring works without them; run needs them.

The public test sets, from your own download (one subfolder per maker in DIR):

  python -m opamibench run <system> --public <set-id> --data DIR -o runs/<system>-<set-id>.jsonl
  python -m opamibench score --public <set-id> --data DIR runs/*.jsonl [--json results.json] [--by lang,type]
"""
import argparse
import json
import operator
import sys
from pathlib import Path

from . import Unsupported
from . import hudoc
from . import public
from .score import SETS, check_predictions, load_data, read_predictions, score

TABLE_SETS = ('pooled',) + SETS
FETCH_MESSAGE = ('legal128 and echr_judgments_120 ship without their texts (see README). '
                 'Fetch them first: python -m opamibench fetch-court, or leave them out with --sets')


def pct(v):
    return '   -  ' if v is None else f'{100 * v:5.1f}%'


def print_table(name, rows):
    print(f'\n{name}')
    print(f"  {'set':20} {'docs':>9}  {'hidden':>6} {'overlap':>7} {'precis.':>7} {'FP/1k':>6}  status")
    for s in TABLE_SETS:
        r = next((r for r in rows if r['set'] == s and r['language_group'] == 'all'), None)
        if r:
            fp = r['false_positive_characters_per_1000']
            print(f"  {s:20} {r['n_docs']:>4}/{r['expected_docs']:<4}  {pct(r['fully_hidden_share'])} "
                  f"{pct(r['any_overlap_found_share']):>7} {pct(r['character_mask_precision']):>7} "
                  f"{'-' if fp is None else f'{fp:.1f}':>6}  {r['status']}")


def print_public_table(name, rows):
    print(f'\n{name}')
    print(f"  {'set / part':30} {'docs':>11}  {'hidden':>6} {'overlap':>7} {'precis.':>7}  {'kind':10}  status")
    for r in rows:
        if r['part'] is None and r['language_group'] != 'all':
            label = f"{r['set']} ({r['language_group']})"
        else:
            label = r['set'] if r['part'] is None else f"  {r['part']}"
        print(f"  {label:30} {r['n_docs']:>5}/{r['expected_docs']:<5}  {pct(r['fully_hidden_share'])} "
              f"{pct(r['any_overlap_found_share']):>7} {pct(r['precision']):>7}  {r['precision_kind'] or '-':10}  "
              f"{r['status']}")


def print_by_table(name, rows):
    print(f'\n{name} (by {"/".join(dict.fromkeys(r["group"] for r in rows))})')
    print(f"  {'set / group':16} {'key':34} {'gold':>6} {'hidden':>6} {'missed':>6} {'overlap':>7} {'precis.':>7}  status")
    for r in rows:
        key = str(r['key']) + (f" ({r['lang']})" if 'lang' in r else '')
        print(f"  {r['set'] + ' ' + r['group']:16} {key:34} {r['gold_spans']:>6} {pct(r['fully_hidden_share'])} "
              f"{r['missed']:>6} {pct(r['any_overlap_found_share']):>7} {pct(r['precision']):>7}  {r['status']}")


def read_checked(path, docs=None, **kw):
    """Rows of a predictions file. A line or row that cannot be used stops the run with one line."""
    try:
        preds = read_predictions(path)
        if docs is not None:
            check_predictions(path, preds, docs, **kw)
    except ValueError as e:
        raise SystemExit(str(e))
    return preds


def cmd_score_public(args):
    full = public.load_public(args.public, args.data)
    loaded = {}
    for path in args.predictions:  # read and check every file before any is scored
        loaded[path] = read_checked(path, full, what=f'document of {args.public}')
    docs = full
    if args.same_docs_as:
        ref = read_checked(args.same_docs_as)
        docs = {k: d for k, d in full.items() if 'spans' in ref.get(k, {})}
    out = {}
    for path in args.predictions:
        name = Path(path).stem
        rows = public.score_public({k: v for k, v in loaded[path].items() if k in docs}, docs)
        out[name] = [{**r, 'data_matches_published': full.data_matches_published} for r in rows]
        print_public_table(name, rows)
        if args.by:
            by_rows, notes = public.score_by({k: v for k, v in loaded[path].items() if k in docs}, docs, args.by)
            for note in dict.fromkeys(notes):
                print(note, file=sys.stderr)
            out[name] += [{**r, 'data_matches_published': full.data_matches_published} for r in by_rows]
            if by_rows:
                print_by_table(name, by_rows)
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=1) + '\n')


def cmd_score(args):
    if getattr(args, 'public', None):
        return cmd_score_public(args)
    everything = load_data(SETS)
    loaded = {}
    for path in args.predictions:  # check against all nine sets before anything narrows them
        loaded[path] = read_checked(path, everything)
    wanted = set(args.sets or SETS)
    docs = {k: d for k, d in everything.items() if k[0] in wanted and (not args.lang or d['lang'] == args.lang)}
    if args.same_docs_as:  # compare like with like: only documents that system returned results for
        ref = read_checked(args.same_docs_as)
        docs = {k: d for k, d in docs.items() if 'spans' in ref.get(k, {})}
    out = {}
    for path in args.predictions:
        name = Path(path).stem
        preds = {k: v for k, v in loaded[path].items() if k in docs}
        out[name] = score(preds, docs)
        if args.lang:  # one language: the en/other split adds nothing
            out[name] = [r for r in out[name] if r['language_group'] == 'all']
        print_table(name, out[name])
    if args.json:
        Path(args.json).write_text(json.dumps(out, indent=1) + '\n')


def _good_key(raw, has_newline):
    """The (set, id) key of a good line, else None."""
    if not has_newline:
        return None
    try:
        r = json.loads(raw.decode('utf-8'))
        if isinstance(r, dict) and 'set' in r and 'id' in r:
            key = (r['set'], r['id'])
            hash(key)
            return key
    except (ValueError, TypeError):
        pass
    return None


def read_done(path):
    """Keys (set, id) of the good lines in an output file; cut off a cut-short last line.

    A good line ends in a newline, is UTF-8, is JSON, and is a dict with set and id.
    Only the last non-blank line may be bad: it is dropped and the file is truncated
    after the last good line. Any other bad line stops the run and leaves the file as is.
    """
    with open(path, 'r+b') as f:
        data = f.read()
        lines, pos = [], 0  # (n, end offset after newline, key or None, blank)
        for n, raw in enumerate(data.split(b'\n'), 1):
            has_nl = pos + len(raw) < len(data)
            end = pos + len(raw) + (1 if has_nl else 0)
            blank = not raw.strip()
            lines.append((n, end, None if blank else _good_key(raw, has_nl), blank))
            pos = end
        content = [l for l in lines if not l[3]]
        last = content[-1] if content else None
        for n, _, key, _ in content:
            if key is None and (n, ) != last[:1]:
                raise SystemExit(f'{path}:{n}: unreadable line; fix or remove it, then run again')
        good = [l for l in content if l[2] is not None]
        keep = good[-1][1] if good else 0
        if keep != len(data):
            f.truncate(keep)
        if last is not None and last[2] is None:
            print(f'dropped a cut-short last line from {path}; that document runs again', file=sys.stderr)
    return {l[2] for l in good}


def checked_spans(result, d, system):
    """[[start, end], ...] as plain ints, sorted; stop with one line if result is not valid for d['text']."""
    def short(v):
        r = repr(v)
        return r if len(r) <= 80 else r[:77] + '...'
    where = f"set {d['set']!r}, id {d['id']!r}"
    if not isinstance(result, (list, tuple)):
        raise SystemExit(f'{system} returned {short(result)} for {where}, not a list of [start, end] pairs')
    n = len(d['text'])
    spans = []
    for item in result:
        span = None
        if isinstance(item, (list, tuple)) and len(item) == 2 \
                and not any(isinstance(v, bool) for v in item):
            try:
                span = [operator.index(item[0]), operator.index(item[1])]
            except TypeError:
                span = None
        if span is None or not 0 <= span[0] < span[1] <= n:
            raise SystemExit(f'{system} returned a bad span {short(item)} for {where}: a span is [start, end] '
                             f'with 0 <= start < end <= {n} (the text length). '
                             'Nothing was written for this document; lines already written are kept.')
        spans.append(span)
    return sorted(spans)


def cmd_run_public(args, out, done):
    """One predictor per distinct setting (labels_by_set, settings_by_set), built when first needed."""
    from .systems import load_system, system_config
    docs = list(public.load_public(args.public, args.data).values())[:args.limit]
    by_part, built = {}, {}

    def predictor(d):
        part = f"{d['set']}/{d['part']}" if d.get('part') is not None else d['set']
        if part not in by_part:
            by_part[part] = json.dumps(system_config(args.system, part), sort_keys=True)
        key = by_part[part]
        if key not in built:
            built[key] = load_system(args.system, part)
        return built[key]
    skipped = 0
    with out.open('a', encoding='utf-8') as f:
        for i, d in enumerate(docs, 1):
            if (d['set'], d['id']) in done:
                continue
            try:
                row = {'set': d['set'], 'id': d['id'], 'spans': checked_spans(predictor(d)(d['text'], d['lang']), d, args.system)}
            except Unsupported as e:
                row = {'set': d['set'], 'id': d['id'], 'skipped': str(e) or 'unsupported'}
                skipped += 1
            f.write(json.dumps(row) + '\n'); f.flush()
            if i % 50 == 0:
                print(f'{i}/{len(docs)}', file=sys.stderr)
    print(f'wrote {out}' + (f' ({skipped} skipped)' if skipped else ''), file=sys.stderr)


def cmd_run(args):
    out = Path(args.output)
    if not getattr(args, 'public', None):
        docs = list(load_data(args.sets or SETS).values())[:args.limit]
        if any('text' not in d for d in docs):  # before the output file or the system is touched
            print(FETCH_MESSAGE, file=sys.stderr)
            raise SystemExit(2)
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
    except OSError as e:
        print(f'cannot create the output folder {out.parent}: {e.strerror}', file=sys.stderr)
        raise SystemExit(2)
    done = read_done(out) if out.exists() else set()  # resume: keep what is there, run the rest
    if getattr(args, 'public', None):
        return cmd_run_public(args, out, done)
    from .systems import load_system
    predict = load_system(args.system)
    skipped = 0
    with out.open('a', encoding='utf-8') as f:
        for i, d in enumerate(docs, 1):
            if (d['set'], d['id']) in done:
                continue
            try:
                row = {'set': d['set'], 'id': d['id'], 'spans': checked_spans(predict(d['text'], d['lang']), d, args.system)}
            except Unsupported as e:
                row = {'set': d['set'], 'id': d['id'], 'skipped': str(e) or 'unsupported'}
                skipped += 1
            f.write(json.dumps(row) + '\n'); f.flush()
            if i % 50 == 0:
                print(f'{i}/{len(docs)}', file=sys.stderr)
    print(f'wrote {out}' + (f' ({skipped} skipped)' if skipped else ''), file=sys.stderr)


def cmd_export_hf(args):
    from .export_hf import export_hf
    export_hf(args.dir)


def cmd_fetch_court(args):
    raise SystemExit(hudoc.fetch_court(args.sets, Path(args.cache).expanduser()))


def add_public(parser):
    parser.add_argument('--public', choices=sorted(public.PUBLIC_SETS),
                        help='use this public test set from your own download (needs --data)')
    parser.add_argument('--data', metavar='DIR',
                        help='folder holding the downloads, one subfolder per maker: '
                        + ', '.join(dict.fromkeys(s['folder'] for s in public.PUBLIC_SETS.values())))


def by_list(text):
    """The --by value: a comma-separated list of lang and type, no repeats."""
    parts = text.split(',')
    bad = [x for x in parts if x not in public.BY]
    if bad:
        raise argparse.ArgumentTypeError(f"unknown value {bad[0]!r}; use lang, type or lang,type")
    if len(set(parts)) != len(parts):
        raise argparse.ArgumentTypeError(f'{text!r} repeats a value; use lang, type or lang,type')
    return parts


def check_public(parser, args):
    if getattr(args, 'by', None) and not args.public:
        parser.error('argument --by: needs --public')
    if bool(args.public) != bool(args.data):
        parser.error('--public and --data go together: give both or neither')
    if args.public and args.sets is not None:
        parser.error('argument --public: not allowed with argument --sets')
    if args.public and getattr(args, 'lang', None):
        parser.error('argument --public: not allowed with argument --lang')


def main():
    p = argparse.ArgumentParser(prog='opamibench', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='cmd', required=True)
    s = sub.add_parser('score', help='score prediction files')
    s.add_argument('predictions', nargs='+')
    s.add_argument('--json', help='also write all rows, with raw counts, to this file')
    s.add_argument('--sets', nargs='*', choices=SETS, help='score only these sets')
    s.add_argument('--lang', help='score only documents in this language, e.g. en')
    s.add_argument('--same-docs-as', metavar='PREDICTIONS', help='score only the documents this file has results for')
    s.add_argument('--by', type=by_list, metavar='lang,type',
                   help='with --public: add rows per language (lang) and per gold type (type), with missed counts')
    s.set_defaults(func=cmd_score)
    add_public(s)
    r = sub.add_parser('run', help='run a system over the data and write predictions')
    r.add_argument('system', help='a name from opamibench/systems.json, or module:function')
    r.add_argument('-o', '--output', required=True)
    r.add_argument('--sets', nargs='*', choices=SETS)
    r.add_argument('--limit', type=int)
    r.set_defaults(func=cmd_run)
    add_public(r)
    f = sub.add_parser('fetch-court', help='rebuild the texts of the two court sets from HUDOC into data/hudoc/')
    f.add_argument('--sets', nargs='+', choices=hudoc.COURT_SETS, default=list(hudoc.COURT_SETS))
    f.add_argument('--cache', default=str(hudoc.DEFAULT_CACHE),
                   help='folder for the downloaded DOCX files (default .hudoc-cache/ in the repository)')
    f.set_defaults(func=cmd_fetch_court)
    h = sub.add_parser('export-hf', help='write the results-only Hugging Face dataset folder and card')
    h.add_argument('dir', help='new or empty folder')
    h.set_defaults(func=cmd_export_hf)
    args = p.parse_args()
    if args.cmd not in ('fetch-court', 'export-hf'):
        check_public(sub.choices[args.cmd], args)
    args.func(args)


if __name__ == '__main__':
    main()
