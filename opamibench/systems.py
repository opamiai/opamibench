"""Adapters: each turns (text, lang) into a list of [start, end] code-point spans.

Settings for every system are in systems.json and match the published run
(November and December 2026). Install only what you need (see README). Each loader imports
its library lazily, so a missing package only breaks that one system.

Your own system: `python -m opamibench run mypkg.mymodule:predict -o out.jsonl`,
where predict(text, lang) returns [[start, end], ...] and may raise
opamibench.Unsupported for a document it cannot process.
"""
import importlib
import json
import os
import re
import sys
import urllib.error
import urllib.request
from urllib.parse import urlsplit
from pathlib import Path

from . import Unsupported

SYSTEMS = json.loads((Path(__file__).with_name('systems.json')).read_text(encoding='utf-8'))
CHUNK = 600  # open models read 600-character pieces, as PII Arena's runner does (MIT, credited in NOTICE)


def chunks(text, size=CHUNK):
    """Cut at the last newline before `size`, else the last space, else hard. No overlap."""
    out, pos = [], 0
    while len(text) - pos > size:
        cut = text.rfind('\n', pos + 1, pos + size)
        if cut < 0:
            cut = text.rfind(' ', pos + 1, pos + size)
        if cut < 0:
            cut = pos + size
        out.append((pos, text[pos:cut]))
        pos = cut
    out.append((pos, text[pos:]))
    return out


def chunked(predict_piece):
    def predict(text, lang):
        if not text.strip():
            return []
        spans = []
        for offset, piece in chunks(text):
            for a, b in predict_piece(piece):
                a, b = max(0, int(a)), min(int(b), len(piece))
                if b > a:
                    spans.append([a + offset, b + offset])
        return spans
    return predict


def snapshot(cfg):
    """Download the pinned revision. GLiNER checkpoints that name a floating backbone
    tokenizer get a local config pointing at the pinned backbone instead."""
    from huggingface_hub import snapshot_download
    path = Path(snapshot_download(cfg['repo'], revision=cfg['revision']))
    dep = cfg.get('backbone_tokenizer')
    if not dep:
        return str(path)
    pinned = snapshot_download(dep['repo'], revision=dep['revision'], allow_patterns=['*.json', '*.txt', '*.model'])
    name = 'config.json' if cfg['family'] == 'gliner2' else 'gliner_config.json'
    prepared = path.parent.parent.parent / 'opamibench-prepared' / f"{cfg['repo'].replace('/', '--')}--{cfg['revision']}"
    prepared.mkdir(parents=True, exist_ok=True)
    for f in path.iterdir():
        if f.name != name and not (prepared / f.name).exists():
            (prepared / f.name).symlink_to(f.resolve())
    body = json.loads((path / name).read_text())
    body['model_name'] = pinned
    (prepared / name).write_text(json.dumps(body))
    return str(prepared)


# --- open models -------------------------------------------------------------

def gliner(cfg):
    from gliner import GLiNER
    m = GLiNER.from_pretrained(snapshot(cfg)).eval()
    return chunked(lambda t: [(e['start'], e['end']) for e in
                              m.batch_predict_entities([t], cfg['labels'], threshold=cfg['threshold'])[0]])


def gliner2(cfg):
    from gliner2 import AutoExtractor
    m = AutoExtractor.from_pretrained(snapshot(cfg)).eval()
    kw = dict(include_spans=True, include_confidence=True, threshold=cfg['threshold'])

    def piece(t):
        r = m.batch_extract_entities([t], cfg['labels'], batch_size=1, **kw)[0]
        return [(it['start'], it['end']) for items in r['entities'].values() for it in items]
    return chunked(piece)


def _pipeline(model, tokenizer=None, device=-1):
    from transformers import pipeline
    pipe = pipeline('token-classification', model=model, tokenizer=tokenizer, aggregation_strategy='simple', device=device)
    maximum = getattr(pipe.model.config, 'max_position_embeddings', None)
    stride = False
    if isinstance(maximum, int) and maximum > 0:
        current = getattr(pipe.tokenizer, 'model_max_length', maximum)
        pipe.tokenizer.model_max_length = min(current if isinstance(current, int) and current > 0 else maximum, maximum)
        stride = bool(getattr(pipe.tokenizer, 'is_fast', False))
    kw = {'stride': 64} if stride else {}
    return chunked(lambda t: [(e['start'], e['end']) for e in pipe(t, **kw)])


def hf(cfg):
    return _pipeline(snapshot(cfg))


def onnx(cfg):
    from optimum.onnxruntime import ORTModelForTokenClassification
    from transformers import AutoTokenizer
    path = snapshot(cfg)
    model = ORTModelForTokenClassification.from_pretrained(path, subfolder=cfg['subfolder'], file_name=cfg['file_name'],
                                                           provider='CPUExecutionProvider')
    return _pipeline(model, AutoTokenizer.from_pretrained(path))


# --- whole-document token classifiers (PIIX-560m, bards.ai EU PII v3) ----------
# Both read the whole document in overlapping 512-token windows (128 tokens shared),
# not in the 600-character pieces above. Only the weights, config and tokenizer are
# downloaded; no Python file from the model repo is fetched or run.

WEIGHTS_ONLY = ['model.safetensors', 'config.json', 'tokenizer.json', 'tokenizer_config.json']
WINDOW, OVERLAP, BATCH = 512, 128, 16


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    return h.hexdigest()


def check_weights(path, expected, repo):
    """Stop unless model.safetensors in `path` has the pinned SHA-256."""
    found = sha256_file(Path(path) / 'model.safetensors')
    if found != expected:
        raise SystemExit(f'{repo}: model.safetensors has SHA-256 {found}, expected {expected}. '
                         f'Delete the cached copy (huggingface-cli delete-cache) and run the same command again.')


def weights_only(cfg):
    """Download the pinned weights, config and tokenizer only, and check the weights hash."""
    from huggingface_hub import snapshot_download
    try:
        path = snapshot_download(cfg['repo'], revision=cfg['revision'], allow_patterns=WEIGHTS_ONLY)
    except Exception as e:  # network, missing repo or revision
        raise SystemExit(f"could not download {cfg['repo']} at revision {cfg['revision']} ({type(e).__name__}). "
                         f"Check the network connection and run the same command again.") from None
    check_weights(path, cfg['sha256'], cfg['repo'])
    return path


def _device():
    import torch
    return 'cuda' if torch.cuda.is_available() else 'mps' if torch.backends.mps.is_available() else 'cpu'


def _windows(tok, text):
    """Token windows over the whole text: [(input_ids, offsets), ...]."""
    enc = tok(text, truncation=True, max_length=WINDOW, stride=OVERLAP,
              return_overflowing_tokens=True, return_offsets_mapping=True)
    return [(ids, [tuple(o) for o in offs]) for ids, offs in zip(enc['input_ids'], enc['offset_mapping'])]


def _run_windows(tok, model, device, windows, batch=BATCH):
    """Logits per window, trimmed to the window's own length (padding removed)."""
    import torch
    out = [None] * len(windows)
    order = sorted(range(len(windows)), key=lambda j: len(windows[j][0]))
    for k in range(0, len(order), batch):
        group = order[k:k + batch]
        n = max(len(windows[j][0]) for j in group)
        ids = torch.full((len(group), n), tok.pad_token_id)
        att = torch.zeros((len(group), n), dtype=torch.long)
        for r, j in enumerate(group):
            ids[r, :len(windows[j][0])] = torch.tensor(windows[j][0])
            att[r, :len(windows[j][0])] = 1
        with torch.inference_mode():
            logits = model(input_ids=ids.to(device), attention_mask=att.to(device)).logits.float().cpu()
        for r, j in enumerate(group):
            out[j] = logits[r, :len(windows[j][0])]
    return out


def edge_pick(windows):
    """windows: [(offsets, values), ...] with one value per token. For each (start, end) offset,
    keep the value from the window where the token is furthest from an edge. Windows are visited
    shortest first (as the model was run); on a tie the first visited keeps the token."""
    best = {}
    for offsets, values in sorted(windows, key=lambda w: len(w[0])):
        m = len(offsets)
        for t, (a, b) in enumerate(offsets):
            if a == b:
                continue
            d = min(t, m - 1 - t)
            if (a, b) not in best or d > best[(a, b)][0]:
                best[(a, b)] = (d, values[t])
    return {k: v[1] for k, v in best.items()}


# PIIX-560m (Tracer). Labels: 'O', then B- and I- for each of the 25 types, in this order.
PIIX_TYPES = ['NAME_GIVEN', 'NAME_FAMILY', 'ORGANIZATION', 'EMAIL_ADDRESS', 'USERNAME', 'LOCATION_ADDRESS',
              'ACCOUNT_NUMBER', 'PHONE_NUMBER', 'EMPLOYEE_ID', 'URL', 'PERSON', 'LOCATION', 'DATE', 'ID_NUMBER',
              'SECRET', 'NETWORK', 'AGE', 'GENDER', 'MARITAL', 'NATIONALITY', 'BELIEF', 'MEDICAL', 'FINANCIAL',
              'HR_RECORD', 'ORG_INDICATOR']
PIIX_LABELS = ['O'] + [f'{p}-{t}' for t in PIIX_TYPES for p in 'BI']


def check_recall(value):
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 8:
        raise SystemExit(f'PIIX-560m: recall must be a whole number from 0 to 8, got {value!r}')
    return value


def piix_decode(text, labels):
    """BIO spans from {(start, end): label id}: an I- token of the same type continues a span
    when only spaces (no line break) lie between them. Edge whitespace is trimmed."""
    spans, cur = [], None
    for (a, b), lab in sorted(labels.items()):
        while a < b and text[a].isspace():
            a += 1
        if a == b:
            continue
        if lab == 0:
            cur = None
            continue
        prefix, kind = PIIX_LABELS[lab].split('-', 1)
        gap = text[cur[1]:a] if cur else ''
        if cur and cur[2] == kind and prefix == 'I' and not gap.strip() and '\n' not in gap:
            cur[1] = b
        else:
            cur = [a, b, kind]
            spans.append(cur)
    out = []
    for a, b, _ in spans:
        while b > a and text[b - 1].isspace():
            b -= 1
        if b > a:
            out.append((a, b))
    return out


_PIIX_WORD = re.compile(r'\w+')


def piix_mask(text, spans):
    """Punctuation padding, whole-word widening, then merging of masks at most one character apart."""
    padded = []
    for a, b in spans:
        while b < len(text) and text[b] in '.,;:!?"\'»)”':
            b += 1
        while a > 0 and text[a - 1] in '"\'«(“':
            a -= 1
        padded.append((a, b))
    words = [m.span() for m in _PIIX_WORD.finditer(text)]
    wide = []
    for a, b in sorted(padded):
        for wa, wb in words:
            if wa < b and wb > a:
                a, b = min(a, wa), max(b, wb)
        wide.append((a, b))
    merged = []
    for a, b in sorted(wide):
        if merged and a - merged[-1][1] <= 1:
            merged[-1] = [merged[-1][0], max(merged[-1][1], b)]
        else:
            merged.append([a, b])
    return merged


def piix(cfg):
    """Tracer-ML/PIIX-560m, weights only. The decoding follows piix.py in the model repo (Apache 2.0,
    credited in NOTICE); that file is not downloaded or run. Tracer's regex rule layer (rules.py) and
    type filter are not used. `recall` (0 to 8) lowers the
    "not sensitive" score before the argmax: 0 is Tracer's precise default, 8 hides the most."""
    recall = check_recall(cfg['recall'])
    path = weights_only(cfg)
    from transformers import AutoTokenizer, XLMRobertaForTokenClassification
    tok = AutoTokenizer.from_pretrained(path)
    device = _device()
    model = XLMRobertaForTokenClassification.from_pretrained(path).to(device).eval()
    if model.config.num_labels != len(PIIX_LABELS):
        raise SystemExit(f"{cfg['repo']}: {model.config.num_labels} labels, expected {len(PIIX_LABELS)}")

    def predict(text, lang):
        if not text.strip():
            return []
        windows = _windows(tok, text)
        per_window = []
        for (_, offsets), logits in zip(windows, _run_windows(tok, model, device, windows)):
            logits = logits.clone()
            logits[:, 0] -= float(recall)  # a positive value makes "not sensitive" less likely
            per_window.append((offsets, logits.argmax(-1).tolist()))
        return piix_mask(text, piix_decode(text, edge_pick(per_window)))
    return predict


# bards.ai EU PII v3: word-level decoding as described on its model card.
_BARDS_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@[\w-]+(?:\.[\w-]+)*\.[A-Za-z]{2,}(?![\w-])")
_BARDS_URLISH = re.compile(r"(https?://|www\.|\w\.[a-z]{2,}\b|/\w)", re.I)
_BARDS_WORD = re.compile(r"[^\s,;|\"<>()\[\]{}*^]+")
BARDS_ID_TYPES = ('PERSON_IDENTIFIER', 'BANK_ACCOUNT_IDENTIFIER', 'PAYMENT_CARD', 'ACCOUNT_IDENTIFIER',
                  'DOCUMENT_IDENTIFIER', 'VEHICLE_IDENTIFIER')


def bards_valid(text, a, b, kind):
    """A link must look like a URL; a phone number needs 5 or more digits, an ID type 2 or more."""
    value = text[a:b]
    digits = sum(c.isdigit() for c in value)
    if kind == 'IDENTIFYING_LINK':
        return bool(_BARDS_URLISH.search(value))
    if kind == 'PHONE_NUMBER':
        return digits >= 5
    if kind in BARDS_ID_TYPES:
        return digits >= 2
    return True


def bards_words(text, chars, types):
    """Word spans from per-character values {start: (type probabilities, B mass)}, where the type
    probabilities have one entry per type in `types` plus a last entry for 'O' (B- and I- pooled).
    One label per word from the mean of its tokens; a word joins the previous span of the same
    type unless a blank line lies between them or its first token looks like a new entity (B mass 0.5+)."""
    spans = []
    for m in _BARDS_WORD.finditer(text):
        ws, we = m.start(), m.end()
        while ws < we and text[ws] in '([{<"\'«„':
            ws += 1
        while we > ws and text[we - 1] in ')]}>"\'».,;:!?':
            we -= 1
        starts = [i for i in range(ws, we) if i in chars]
        if not starts:
            continue
        mean = [sum(chars[i][0][k] for i in starts) / len(starts) for k in range(len(types) + 1)]
        k = max(range(len(mean)), key=mean.__getitem__)
        if k == len(types):
            continue
        kind, b_mass = types[k], chars[starts[0]][1]
        if (spans and spans[-1][2] == kind and text[spans[-1][1]:ws].strip(' ,-/.()') == ''
                and '\n\n' not in text[spans[-1][1]:ws] and b_mass < 0.5):
            spans[-1][1] = we
        else:
            spans.append([ws, we, kind])
    return [tuple(s) for s in spans]


def bards_spans(text, chars, types):
    """Word spans that pass the format checks, with every regex email replacing what it overlaps."""
    spans = [(a, b) for a, b, kind in bards_words(text, chars, types) if bards_valid(text, a, b, kind)]
    emails = [m.span() for m in _BARDS_EMAIL.finditer(text)]
    spans = [s for s in spans if not any(s[0] < e and a < s[1] for a, e in emails)] + emails
    return [list(s) for s in sorted(spans)]


def bards_word(cfg):
    """bardsai/eu-pii-anonimization-multilang-v3, weights only. The word-level decoding follows
    pii_detector.py in the model repo (Apache 2.0, credited in NOTICE); that file is not downloaded or run. Where windows
    overlap, each token comes from the window where it is furthest from an edge."""
    path = weights_only(cfg)
    import torch
    from transformers import AutoTokenizer, ModernBertForTokenClassification
    tok = AutoTokenizer.from_pretrained(path)
    device = _device()
    model = ModernBertForTokenClassification.from_pretrained(path, dtype=torch.float32).to(device).eval()
    id2label = {int(k): v for k, v in model.config.id2label.items()}
    types = sorted({v.split('-', 1)[1] for v in id2label.values() if v != 'O'})
    to_type = torch.zeros(len(id2label), len(types) + 1)
    for i, label in id2label.items():
        to_type[i, len(types) if label == 'O' else types.index(label.split('-', 1)[1])] = 1
    is_b = torch.tensor([1.0 if id2label[i].startswith(('B-', 'S-')) else 0.0 for i in range(len(id2label))])

    def predict(text, lang):
        if not text.strip():
            return []
        windows = _windows(tok, text)
        per_window = []
        for (_, offsets), logits in zip(windows, _run_windows(tok, model, device, windows)):
            probs = logits.softmax(-1)
            per_window.append((offsets, list(zip((probs @ to_type).tolist(), (probs @ is_b).tolist()))))
        chars = {}
        for (a, b), value in edge_pick(per_window).items():
            while a < b - 1 and text[a].isspace():  # offsets may include the leading space
                a += 1
            chars[a] = value
        return bards_spans(text, chars, types)
    return predict


# --- remote model code -------------------------------------------------------

# Systems that run Python code shipped in the model repo (transformers trust_remote_code=True).
# Allowed only for exactly this repo and commit; editing systems.json does not change it.
REMOTE_CODE = {'pplx': ('perplexity-ai/pplx-pii-masking', 'f1f90a53823f5df0a1344c1e137d9fffdaab54d6')}
# Adapter families (functions in this file) that pass trust_remote_code=True.
REMOTE_CODE_FAMILIES = {'pplx'}
_OWN_COPY = 'python -m opamibench run mymodule:predict -o out.jsonl'


def check_remote_code(name, cfg):
    """Stop unless this entry is a pinned remote-code system used unchanged. Runs before any download."""
    pinned = '; '.join(f'{n} at {r} revision {v}' for n, (r, v) in REMOTE_CODE.items())
    if name not in REMOTE_CODE and cfg.get('family') in REMOTE_CODE_FAMILIES:
        raise SystemExit(f"{name} uses the adapter family {cfg['family']}, which runs Python code from the model repo "
                         f"(trust_remote_code=True). That is only allowed for the systems pinned in "
                         f"opamibench/systems.py (REMOTE_CODE): {pinned}. Run your own copy with: {_OWN_COPY}")
    if name not in REMOTE_CODE and cfg.get('trust_remote_code'):
        raise SystemExit(f'{name} asks for trust_remote_code in systems.json, but no revision is allowed for it '
                         f'in opamibench/systems.py (REMOTE_CODE).')
    repo, revision = REMOTE_CODE[name]
    if cfg.get('repo') != repo or cfg.get('revision') != revision:
        raise SystemExit(f"{name} runs Python code from its model repo, so it only runs at {repo} revision {revision}. "
                         f"opamibench/systems.json asks for {cfg.get('repo')} revision {cfg.get('revision')}. "
                         f"Put the pinned revision back, or run your own copy with: {_OWN_COPY}")
    if cfg.get('trust_remote_code') is not True:
        raise SystemExit(f'{name} runs Python code from its model repo, but systems.json does not say so '
                         f'("trust_remote_code": true is missing).')


def _strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, (list, tuple)):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, dict):
        for v in value.values():
            yield from _strings(v)


def check_remote_snapshot(path, revision):
    """Stop unless the downloaded folder is the pinned commit and loads no code from another repo."""
    path = Path(path)
    if path.name != revision:
        raise SystemExit(f'pplx: downloaded folder {path} is not revision {revision}; stopping before running its code.')
    for fname in ('config.json', 'tokenizer_config.json'):
        f = path / fname
        if not f.is_file():
            continue
        auto_map = json.loads(f.read_text(encoding='utf-8')).get('auto_map')
        for value in _strings(auto_map):
            if '--' in value:
                raise SystemExit(f'pplx: {fname} auto_map loads code from another repo ({value}); '
                                 f'stopping before running it.')


def pplx(cfg):
    check_remote_code('pplx', cfg)
    import torch
    import transformers.modeling_utils as mu
    from transformers import AutoModel, AutoTokenizer
    original = mu.PreTrainedModel.post_init

    def post_init(self):  # the remote code keeps its CRF in fp32 by a rule newer transformers rejects
        if getattr(self, '_keep_in_fp32_modules_strict', None):
            self._keep_in_fp32_modules_strict = [x for x in self._keep_in_fp32_modules_strict if not x.startswith('viterbi.')]
        return original(self)
    mu.PreTrainedModel.post_init = post_init
    path = snapshot(cfg)
    check_remote_snapshot(path, cfg['revision'])
    print(f"pplx: running Python code from the model repo {cfg['repo']} at revision {cfg['revision']} "
          f"(trust_remote_code=True)", file=sys.stderr)
    m = AutoModel.from_pretrained(path, trust_remote_code=True, torch_dtype=torch.float32).eval()
    m.tokenizer = AutoTokenizer.from_pretrained(path, trust_remote_code=True)
    return chunked(lambda t: [(s.start, s.end) for s in m.predict(t)[0]])


def openmed_bioes(cfg):
    """OpenMed's documented decoding: constrained BIOES Viterbi, no biases, whitespace trimmed."""
    import torch
    from transformers import AutoModelForTokenClassification, AutoTokenizer
    path = snapshot(cfg)
    model = AutoModelForTokenClassification.from_pretrained(path, torch_dtype=torch.float32).eval()
    tok = AutoTokenizer.from_pretrained(path)
    labels = [model.config.id2label[i] for i in range(model.config.num_labels)]
    tags = [('O', '') if s == 'O' else (s[:1], s[2:]) for s in labels]
    allowed = torch.tensor([[(b in 'OBS' if a in 'OES' else b in 'IE' and x == y) for b, y in tags] for a, x in tags])
    trans = torch.where(allowed, 0.0, -torch.inf)
    no_start = [i for i, (t, _) in enumerate(tags) if t not in 'OBS']
    no_end = [i for i, (t, _) in enumerate(tags) if t not in 'OES']

    def piece(text):
        enc = tok(text, return_tensors='pt', return_offsets_mapping=True)
        offsets = enc.pop('offset_mapping')[0].tolist()
        with torch.inference_mode():
            logits = model(**enc).logits[0]
        keep = [i for i, (s, e) in enumerate(offsets) if e > s]
        if not keep:
            return []
        logits, offsets = logits[keep], [offsets[i] for i in keep]
        values = logits[0].float().clone(); values[no_start] = -torch.inf
        back = []
        for row in logits[1:]:
            best, index = (values[:, None] + trans).max(0)
            values = best + row.float(); back.append(index)
        values[no_end] = -torch.inf
        path = [int(values.argmax())]
        for row in reversed(back):
            path.append(int(row[path[-1]]))
        out, start = [], None
        for i, t in enumerate(reversed(path)):
            prefix = tags[t][0]
            if prefix in 'BS':
                start = offsets[i][0]
            if prefix in 'ES':
                a, b = start, offsets[i][1]
                while a < b and text[a].isspace(): a += 1
                while b > a and text[b - 1].isspace(): b -= 1
                if a < b:
                    out.append((a, b))
        return out
    return chunked(piece)


def opf(cfg):
    os.environ['OPF_MOE_TRITON'] = '0'
    from opf import OPF
    path = snapshot(cfg)
    c = json.loads((Path(path) / 'config.json').read_text())
    nctx = next(c[k] for k in ('default_n_ctx', 'initial_context_length', 'max_position_embeddings') if isinstance(c.get(k), int))
    detector = OPF(model=path, device='cpu', context_window_length=nctx)
    return lambda text, lang: [[s.start, s.end] for s in detector.redact(text).detected_spans]


def presidio(cfg):
    import yaml
    import presidio_analyzer
    from presidio_analyzer import AnalyzerEngine
    from presidio_analyzer.nlp_engine import NlpEngineProvider
    models = cfg['spacy_models']
    conf = yaml.safe_load((Path(presidio_analyzer.__file__).parent / 'conf' / 'default.yaml').read_text())
    if cfg['org_on']:  # the default config ignores spaCy's ORG label; this variant keeps it
        ner = conf['ner_model_configuration']
        ner['labels_to_ignore'] = [x for x in ner['labels_to_ignore'] if x != 'ORGANIZATION']
    conf['models'] = [{'lang_code': k, 'model_name': v} for k, v in models.items()]
    engine = AnalyzerEngine(nlp_engine=NlpEngineProvider(nlp_configuration=conf).create_engine(),
                            supported_languages=list(models))  # default registry, score threshold 0
    route = lambda lang: lang if lang in models and lang != 'xx' else 'xx'
    return lambda text, lang: [[r.start, r.end] for r in engine.analyze(text=text, language=route(lang))]


# --- cloud services ------------------------------------------------------------

def _need(name, system, hint=''):
    """The value of environment variable `name`; stop with one line if it is not set or empty."""
    value = os.environ.get(name, '')
    if not value.strip():
        raise SystemExit(f'{system} needs the environment variable {name}, which is not set.{hint}')
    return value


# Sent on every API request. Some API hosts refuse Python's default User-Agent (for example HTTP 403).
USER_AGENT = 'opamibench/1.0.0 (+https://github.com/opamiai/opamibench)'


def _post(url, body, headers, opener=None, *, service=None, key_name=None):
    req = urllib.request.Request(url, json.dumps(body).encode(),
                                 {'Content-Type': 'application/json', 'User-Agent': USER_AGENT, **headers})
    try:
        with (opener.open(req, timeout=90) if opener else urllib.request.urlopen(req, timeout=90)) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        code = e.code
        e.close()
        service = service or 'the API'
        if code in (401, 403):
            whose = f' in {key_name}' if key_name else ''
            extra = ' Keys come from https://console.opami.ai.' if key_name == 'OPAMI_API_KEY' else ''
            raise SystemExit(f'{service} refused the key{whose} (HTTP {code}). '
                             f'Check the key and run the same command again.{extra}') from None
        if code == 429:
            raise SystemExit(f'{service} rate limit hit (HTTP 429). Lines already written are kept; '
                             f'run the same command again to resume.') from None
        if code == 413:
            raise Unsupported('too long for the API') from None
        if code >= 500:
            raise SystemExit(f'{service} returned HTTP {code}. Lines already written are kept; '
                             f'run the same command again to resume.') from None
        raise
    except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
        reason = getattr(e, 'reason', e)
        reason = ' '.join(str(reason).split()) or type(reason).__name__
        raise SystemExit(f'{service or "the API"} could not be reached ({reason}). '
                         f'Lines already written are kept; run the same command again to resume.') from None


def _dlp_status(code):
    """Stop with one line on a refused call or a rate limit from Google Cloud DLP; other codes pass."""
    if code in (401, 403):
        raise SystemExit(f'Google Cloud DLP refused the credentials (HTTP {code}). Check application-default '
                         f'credentials, GOOGLE_CLOUD_PROJECT and that the DLP API is enabled, then run the same command again.')
    if code == 429:
        raise SystemExit('Google Cloud DLP rate limit hit (HTTP 429). Lines already written are kept; '
                         'run the same command again to resume.')


def google_dlp(cfg):
    """Needs GOOGLE_CLOUD_PROJECT and application-default credentials (gcloud auth application-default login)."""
    project = _need('GOOGLE_CLOUD_PROJECT', 'google-dlp')
    import google.auth
    from google.auth.transport.requests import AuthorizedSession
    creds, _ = google.auth.default(scopes=['https://www.googleapis.com/auth/cloud-platform'])
    session = AuthorizedSession(creds)
    url = f'https://dlp.googleapis.com/v2/projects/{project}/locations/global/content:inspect'
    types, n = cfg['info_types'], cfg['info_types_per_request']

    def predict(text, lang):
        spans = []
        for i in range(0, len(types), n):
            r = session.post(url, json={'item': {'value': text}, 'inspectConfig': {
                'infoTypes': [{'name': t} for t in types[i:i + n]], 'minLikelihood': cfg['min_likelihood'],
                'includeQuote': False, 'limits': {'maxFindingsPerRequest': cfg['max_findings_per_request']}}}, timeout=90)
            _dlp_status(r.status_code)
            r.raise_for_status(); result = r.json().get('result', {})
            if result.get('findingsTruncated'):
                raise Unsupported('findings truncated')
            for f in result.get('findings', []):
                cp = f['location']['codepointRange']
                spans.append([int(cp.get('start', 0)), int(cp['end'])])
        return spans
    return predict


def azure(cfg):
    """Needs AZURE_LANGUAGE_ENDPOINT and AZURE_LANGUAGE_KEY. The endpoint must be https (http only for localhost or 127.0.0.1); it is checked before the key is read. Redirects are not followed, so the key goes only to AZURE_LANGUAGE_ENDPOINT."""
    raw = _need('AZURE_LANGUAGE_ENDPOINT', 'azure-ai-language')
    _check_https_url('AZURE_LANGUAGE_ENDPOINT', raw)
    endpoint = raw.rstrip('/')
    key = _need('AZURE_LANGUAGE_KEY', 'azure-ai-language')
    opener = urllib.request.build_opener(_RefuseRedirect('AZURE_LANGUAGE_ENDPOINT'))
    url = f"{endpoint}/language/:analyze-text?api-version={cfg['api_version']}"
    size = cfg['max_chars']

    def pieces(text):
        out, i = [], 0
        while i < len(text):
            j = min(i + size, len(text))
            if j < len(text):
                k = max(text.rfind('\n', i, j), text.rfind(' ', i, j))
                j = k + 1 if k > i + size // 2 else j
            out.append((i, text[i:j])); i = j
        return out

    def predict(text, lang):
        code = cfg['language_map'].get(lang, lang)
        if code not in cfg['languages']:
            raise Unsupported(f'language {lang}')
        spans = []
        for offset, piece in pieces(text):
            r = _post(url, {'kind': 'PiiEntityRecognition',
                            'parameters': {'modelVersion': cfg['model_version'], 'domain': 'none', 'piiCategories': ['All'],
                                           'loggingOptOut': True, 'stringIndexType': 'UnicodeCodePoint'},
                            'analysisInput': {'documents': [{'id': '1', 'language': code, 'text': piece}]}},
                      {'Ocp-Apim-Subscription-Key': key}, opener=opener,
                      service='Azure AI Language', key_name='AZURE_LANGUAGE_KEY')
            (doc,) = r['results']['documents']
            if doc.get('warnings'):
                raise Unsupported('service warning')
            spans += [[offset + e['offset'], offset + e['offset'] + e['length']] for e in doc['entities']]
        return spans
    return predict


_AWS_NO_REGION = ('aws-comprehend needs an AWS region. Set AWS_DEFAULT_REGION (for example us-east-1), '
                  'then run the same command again.')
_AWS_NO_CREDENTIALS = ('aws-comprehend found no AWS credentials. Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY, '
                       'or AWS_PROFILE, then run the same command again.')


def _comprehend_error(e):
    """Stop with one line for the known Amazon Comprehend error codes; return for any other code."""
    try:
        code = e.response.get('Error', {}).get('Code', '')
    except AttributeError:
        return
    if code in ('ThrottlingException', 'TooManyRequestsException'):
        raise SystemExit(f'Amazon Comprehend rate limit hit ({code}). Lines already written are kept; '
                         f'run the same command again to resume.') from None
    if code == 'AccessDeniedException':
        raise SystemExit('Amazon Comprehend refused the credentials (AccessDeniedException). Check that the AWS '
                         'identity in use is allowed comprehend:DetectPiiEntities, then run the same command again.') from None
    if code == 'UnrecognizedClientException':
        raise SystemExit('Amazon Comprehend refused the credentials (UnrecognizedClientException). Check '
                         'AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and AWS_SESSION_TOKEN, or AWS_PROFILE, '
                         'then run the same command again.') from None


def comprehend(cfg):
    """Needs AWS credentials (any boto3 method) and a region, e.g. AWS_DEFAULT_REGION=us-east-1."""
    import boto3
    from botocore.exceptions import ClientError, NoCredentialsError, NoRegionError
    try:
        client = boto3.client('comprehend')
    except NoRegionError:
        raise SystemExit(_AWS_NO_REGION) from None

    def predict(text, lang):
        if lang not in cfg['languages'] or len(text.encode()) > cfg['max_bytes']:
            raise Unsupported(f'language {lang} or size')
        try:
            r = client.detect_pii_entities(Text=text, LanguageCode=lang)
        except NoCredentialsError:
            raise SystemExit(_AWS_NO_CREDENTIALS) from None
        except NoRegionError:
            raise SystemExit(_AWS_NO_REGION) from None
        except ClientError as e:
            _comprehend_error(e)
            raise
        return [[e['BeginOffset'], e['EndOffset']] for e in r['Entities']]
    return predict


LOCAL_HOSTS = ('localhost', '127.0.0.1')


def _check_https_url(name, url):
    """Exit unless url is https, or http to localhost / 127.0.0.1 (local testing)."""
    try:
        parts = urlsplit(url)
        scheme, host = parts.scheme.lower(), parts.hostname
    except ValueError:  # malformed host, e.g. 'http://[::1'
        scheme, host = '', None
    if host and (scheme == 'https' or (scheme == 'http' and host in LOCAL_HOSTS)):
        return
    raise SystemExit(f'{name} must start with https:// (http only for localhost or 127.0.0.1), got {url!r}')


def _check_opami_url(url):
    return _check_https_url('OPAMI_API_URL', url)


class _RefuseRedirect(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect, so the API key is sent only to the configured URL."""
    def __init__(self, name='OPAMI_API_URL'):
        self.name = name

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        fp.close()
        raise SystemExit(
            f'{self.name} answered with a redirect ({code}) to {newurl!r}. Redirects are not followed, '
            f'so the API key is not sent again. Set {self.name} to the final https URL.')


def opami(cfg):
    """Needs OPAMI_API_KEY. OPAMI_API_URL defaults to the public API and must be https (http only for localhost or 127.0.0.1); it is checked before the key is read. Redirects are not followed, so the key goes only to OPAMI_API_URL. OPAMI_MODEL defaults to protect-v1, the model of the published run."""
    url = os.environ.get('OPAMI_API_URL', 'https://api-protect.opami.ai')
    _check_opami_url(url)
    key = _need('OPAMI_API_KEY', 'opami-protect',
                ' Get a key at https://console.opami.ai, then set OPAMI_API_KEY and run the same command again.')
    model = os.environ.get('OPAMI_MODEL', 'protect-v1')
    opener = urllib.request.build_opener(_RefuseRedirect)
    return lambda text, lang: [[d['start'], d['end']] for d in _post(
        url.rstrip('/') + '/v1/detect', {'model': model, 'text': text}, {'Authorization': f'Bearer {key}'},
        opener=opener, service='the Opami Protect API', key_name='OPAMI_API_KEY')['detections']]


def _by_set(table, part):
    """The value for `<set>/<part>`, else for `<set>`, else None."""
    for key in (part, part.split('/')[0]):
        if key in table:
            return table[key]
    return None


def system_config(name, part=None):
    """Settings of a systems.json entry for one public set or part (`<set>` or `<set>/<part>`).

    labels_by_set and settings_by_set are looked up by part, then by set; without a
    match the entry's own labels and settings apply. None for a module:function system.
    """
    if ':' in name:
        return None
    if name not in SYSTEMS:
        raise SystemExit(f'unknown system {name!r}; known: {", ".join(SYSTEMS)}')
    cfg = SYSTEMS[name]
    if part:
        settings = _by_set(cfg.get('settings_by_set', {}), part)
        labels = _by_set(cfg.get('labels_by_set', {}), part)
        cfg = {**cfg, **(settings or {})}
        if labels is not None:
            cfg['labels'] = labels
    return cfg


def load_system(name, part=None):
    if ':' in name:
        module, func = name.split(':')
        return getattr(importlib.import_module(module), func)
    cfg = system_config(name, part)
    if name in REMOTE_CODE or cfg.get('trust_remote_code') or cfg.get('family') in REMOTE_CODE_FAMILIES:
        check_remote_code(name, cfg)
    return globals()[cfg['family']](cfg)
