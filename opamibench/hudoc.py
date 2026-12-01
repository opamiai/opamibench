"""Rebuild the texts of the two court sets from HUDOC. Standard library only.

legal128 and echr_judgments_120 hold passages of judgments of the European
Court of Human Rights. Until the Court permits it, the repository ships them
without their texts: each row in data/<set>.jsonl keeps its labels and gains
text_length, text_sha256 and a hudoc locator {url, paragraphs, edits}.

  python -m opamibench fetch-court [--sets legal128 echr_judgments_120] [--cache DIR]

downloads each judgment once from HUDOC's DOCX conversion (kept in the cache,
default .hudoc-cache/), cuts the passage out, checks its length and SHA-256,
and writes the full rows to the git-ignored data/hudoc/<set>.jsonl. A set's
file is written only when every row passes and the whole file is byte for byte
the file we scored (FILE_SHA256). The loader in score.py then uses the texts.

Locator:
- paragraphs: [first, last], inclusive, counting only the non-empty DOCX
  paragraphs the set's extraction rule returns. legal128 uses the legacy rule
  and joins with "\\n"; echr_judgments_120 uses the runs rule and joins with
  "\\n\\n" (see paragraph_texts).
- edits: [[at, old, new], ...] on the joined text, applied from the highest
  `at` down; only on rows HUDOC changed after we labelled them. At most
  EDIT_GUARD characters per row, counting every old and new string.

When the Court permits it, putting the texts back is one change:
1. cp data/hudoc/legal128.jsonl data/legal128.jsonl, and the same for
   echr_judgments_120. This gives back the exact files we scored.
2. In data/SHA256SUMS, put back the two old lines for these files. Their
   values are FILE_SHA256 below.
3. Change back the lines that say the texts are fetched:
   - README.md: the sentences on why the two court sets ship without text and
     how to fetch them, and the "Court judgment texts" line under Licences;
   - LICENSE-DATA: the paragraph on the texts of echr_judgments_120 and legal128;
   - NOTICE: the HUDOC credit for the court texts;
   - data/README.md: the legal128 and echr_judgments_120 set descriptions, the
     description of the text_length, text_sha256 and hudoc fields, and the
     licence line at the end.
The loader already prefers a `text` in the row, so no code has to change. The
fetch-court command and the hudoc fields may stay or go.
"""
import hashlib
import io
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / 'data'
FETCHED = DATA / 'hudoc'
DEFAULT_CACHE = ROOT / '.hudoc-cache'

COURT_SETS = ('legal128', 'echr_judgments_120')
# SHA-256 of the full files we scored, as data/SHA256SUMS listed them before the texts were removed.
FILE_SHA256 = {
    'legal128': '8c74a7bb2d227b84648b76aab63e2ceca1e02663bffdf53f0d2f4d890f681d29',
    'echr_judgments_120': '4b356b601133175f03ad60e1941c92b777b0089bf1bf8d8a87dda6e031e6c265',
}
# Paragraph separator and extraction rule per set: False legacy, True runs.
RULES = {'legal128': ('\n', False), 'echr_judgments_120': ('\n\n', True)}
FULL_KEYS = ('id', 'set', 'lang', 'text', 'gold', 'complete_labels', 'clean_control')

DOCX_URL = 'https://hudoc.echr.coe.int/app/conversion/docx/?library=ECHR&id={id}&filename={id}.docx'
PAGE_URL = 'https://hudoc.echr.coe.int/eng?i={id}'
USER_AGENT = 'opamibench (+https://github.com/opamiai/opamibench)'
PAUSE = 1.0           # seconds between network requests
TIMEOUT = 60          # seconds per request
ATTEMPTS = 5          # tries per document on 429 / 503
MAX_RETRY_AFTER = 120
MAX_DOWNLOAD = 10 * 1024 * 1024
MAX_DOCUMENT_XML = 50 * 1024 * 1024
EDIT_GUARD = 20
ID = re.compile(r'001-[0-9]{6}')
W = '{http://schemas.openxmlformats.org/wordprocessingml/2006/main}'

CREDIT = ('Court texts (c) ECHR-CEDH, from HUDOC (https://hudoc.echr.coe.int). '
          "Reuse follows the Court's terms.")
CERT_MESSAGE = ("Python could not verify HUDOC's certificate. On macOS with Python from python.org, run "
                '"Install Certificates.command" in its Applications folder, or set SSL_CERT_FILE.')
FORBIDDEN_MESSAGE = ('HUDOC refused the request (403); it may block automated downloads from your network. '
                     'Try again later or from another network.')


class RowError(Exception):
    """This row cannot be rebuilt; the others go on."""


class StopFetch(Exception):
    """No row can be fetched (certificate problem); stop the run."""


def differs(doc_id):
    return RowError(f"{doc_id}: HUDOC's text differs from the one we labelled; not written. Please open an issue.")


def mismatch_message(name):
    return (f'data/hudoc/{name}.jsonl does not match data/{name}.jsonl; '
            'run python -m opamibench fetch-court again')


# Extraction

def paragraph_texts(document_xml, runs):
    """Non-empty paragraph texts of word/document.xml, untrimmed.

    Legacy rule (runs False, legal128): every descendant of the paragraph. w:t
    adds its text, w:tab a tab (tab-stop definitions in w:pPr/w:tabs too),
    w:br and w:cr a line break; w:noBreakHyphen is dropped.
    Runs rule (runs True, echr_judgments_120): only the children of w:r. As
    above, plus w:noBreakHyphen as U+2011 and w:softHyphen as U+00AD.
    """
    root = ET.fromstring(document_xml)
    out = []
    for p in root.iter(W + 'p'):
        nodes = (n for r in p.iter(W + 'r') for n in r) if runs else p.iter()
        parts = []
        for n in nodes:
            if n.tag == W + 't':
                parts.append(n.text or '')
            elif n.tag == W + 'tab':
                parts.append('\t')
            elif n.tag in (W + 'br', W + 'cr'):
                parts.append('\n')
            elif runs and n.tag == W + 'noBreakHyphen':
                parts.append('‑')
            elif runs and n.tag == W + 'softHyphen':
                parts.append('­')
        text = ''.join(parts)
        if text.strip():
            out.append(text)
    return out


def document_xml(content):
    """word/document.xml of a DOCX file; ValueError when it is not one."""
    if content[:2] != b'PK':
        raise ValueError('not a DOCX file')
    try:
        with zipfile.ZipFile(io.BytesIO(content)) as z:
            try:
                info = z.getinfo('word/document.xml')
            except KeyError:
                raise ValueError('no word/document.xml in the DOCX file')
            if info.file_size > MAX_DOCUMENT_XML:
                raise ValueError('word/document.xml is larger than 50 MB')
            return z.read(info)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, EOFError, OSError) as e:
        raise ValueError(f'the DOCX file does not unzip ({e})')


def edit_size(edits):
    return sum(len(old) + len(new) for _, old, new in edits)


def rebuild_text(label, paragraphs, sep):
    """The labelled text from the set's paragraphs and the row's locator; RowError if it differs."""
    doc_id, hudoc = label['id'], label.get('hudoc') or {}
    rng, edits = hudoc.get('paragraphs'), hudoc.get('edits', [])
    if (not isinstance(rng, list) or len(rng) != 2 or any(type(x) is not int for x in rng)
            or not 0 <= rng[0] <= rng[1] < len(paragraphs)):
        raise differs(doc_id)
    if (not isinstance(edits, list)
            or any(not isinstance(e, list) or len(e) != 3 or type(e[0]) is not int
                   or not isinstance(e[1], str) or not isinstance(e[2], str) for e in edits)):
        raise differs(doc_id)
    if edit_size(edits) > EDIT_GUARD:
        raise RowError(f'{doc_id}: hudoc.edits change more than {EDIT_GUARD} characters; not written.')
    text = sep.join(paragraphs[rng[0]:rng[1] + 1])
    for at, old, new in sorted(edits, key=lambda e: e[0], reverse=True):
        if not 0 <= at <= len(text) or text[at:at + len(old)] != old:
            raise differs(doc_id)
        text = text[:at] + new + text[at + len(old):]
    if len(text) != label.get('text_length') or sha256_text(text) != label.get('text_sha256'):
        raise differs(doc_id)
    return text


def sha256_text(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def full_row(label, text):
    """The row as we scored it, keys in FULL_KEYS order."""
    row = {k: label[k] for k in FULL_KEYS if k != 'text'}
    row['text'] = text
    return {k: row[k] for k in FULL_KEYS}


def serialise(row):
    return json.dumps(row, ensure_ascii=False) + '\n'


# Network

class Fetcher:
    """Gets each judgment's DOCX from the cache or, one at a time and politely, from HUDOC."""

    def __init__(self, cache):
        self.cache = Path(cache)
        self.requests = 0
        self.busy = 0  # 429 and 503 answers

    def get(self, doc_id):
        if not ID.fullmatch(doc_id):
            raise RowError(f'{doc_id!r}: not a HUDOC id (001- and six digits); nothing requested.')
        path = self.cache / f'{doc_id}.docx'
        if path.is_file():
            content = path.read_bytes()
            try:
                document_xml(content)
                return content
            except ValueError:
                path.unlink()  # a broken cached file: fetch it again, once
        content = self.download(doc_id)
        self.cache.mkdir(parents=True, exist_ok=True)
        part = path.with_name(path.name + '.part')
        part.write_bytes(content)
        os.replace(part, path)
        return content

    def request(self, url, wait):
        delay = max(wait, PAUSE if self.requests else 0)
        if delay:
            time.sleep(delay)
        self.requests += 1
        req = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            body = resp.read(MAX_DOWNLOAD + 1)
        return body

    def download(self, doc_id):
        url, wait = DOCX_URL.format(id=doc_id), 0
        for attempt in range(1, ATTEMPTS + 1):
            try:
                body = self.request(url, wait)
            except urllib.error.HTTPError as e:
                if e.code in (429, 503):
                    self.busy += 1
                    wait = retry_after(e.headers, attempt)
                    continue
                if e.code == 403:
                    raise RowError(f'{doc_id}: {FORBIDDEN_MESSAGE}')
                if e.code == 404:
                    raise RowError(f'HUDOC no longer has {doc_id}.')
                raise RowError(f'{doc_id}: HUDOC answered HTTP {e.code}.')
            except urllib.error.URLError as e:
                if isinstance(e.reason, ssl.SSLCertVerificationError):
                    raise StopFetch(CERT_MESSAGE)
                raise RowError(f'{doc_id}: network error: {e.reason}')
            except ssl.SSLCertVerificationError:
                raise StopFetch(CERT_MESSAGE)
            except Exception as e:  # timeouts, resets, bad HTTP: name the row and go on
                raise RowError(f'{doc_id}: network error: {e!r}')
            if len(body) > MAX_DOWNLOAD:
                raise RowError(f'{doc_id}: HUDOC sent more than 10 MB; not cached.')
            try:
                document_xml(body)
            except ValueError as e:
                raise RowError(f'{doc_id}: HUDOC did not send a usable DOCX file ({e}); not cached.')
            return body
        raise RowError(f'{doc_id}: HUDOC is busy (HTTP 429 or 503) after {ATTEMPTS} attempts.')


def retry_after(headers, attempt):
    """Seconds to wait: Retry-After (seconds; a date counts as absent), at most 120; else 10 s times the attempt."""
    value = (headers.get('Retry-After') if headers is not None else None) or ''
    try:
        seconds = float(value.strip())
    except ValueError:  # a date counts as absent
        seconds = None
    if seconds is None or seconds != seconds:
        return 10 * attempt
    return min(max(seconds, 0), MAX_RETRY_AFTER)


# Sets

def read_jsonl(path):
    with open(path, encoding='utf-8') as f:
        return [json.loads(line) for line in f if line.strip()]


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def fetch_set(name, fetcher, data=DATA, out_dir=FETCHED, expected=None, log=sys.stderr):
    """Rebuild one set. Returns (status, failures); status is 'there', 'written' or 'failed'."""
    expected = expected or FILE_SHA256[name]
    out = Path(out_dir) / f'{name}.jsonl'
    if out.is_file() and file_sha256(out) == expected:
        return 'there', []
    sep, runs = RULES[name]
    labels = read_jsonl(Path(data) / f'{name}.jsonl')
    lines, failures = [], []
    for i, label in enumerate(labels, 1):
        try:
            if 'text' in label:  # the texts are back in the repository
                text = label['text']
            else:
                try:
                    paragraphs = paragraph_texts(document_xml(fetcher.get(label['id'])), runs)
                except (ValueError, ET.ParseError):
                    raise differs(label['id'])
                text = rebuild_text(label, paragraphs, sep)
            lines.append(serialise(full_row(label, text)))
        except RowError as e:
            failures.append(str(e))
        if i % 25 == 0:
            print(f'{name}: {i}/{len(labels)}', file=log, flush=True)
    if failures:
        return 'failed', failures
    out.parent.mkdir(parents=True, exist_ok=True)
    part = out.with_name(out.name + '.partial')
    part.write_bytes(''.join(lines).encode('utf-8'))
    if file_sha256(part) != expected:
        part.unlink()
        return 'failed', [f'data/hudoc/{name}.jsonl: the rebuilt file differs from the one we scored; not written. '
                          'Please open an issue.']
    os.replace(part, out)
    return 'written', []


def fetch_court(sets=COURT_SETS, cache=DEFAULT_CACHE, data=DATA, out_dir=FETCHED, out=sys.stdout, log=sys.stderr):
    """The fetch-court command. Returns the exit code: 0 all sets there, 1 any failure."""
    fetcher, code = Fetcher(cache), 0
    try:
        for name in sets:
            status, failures = fetch_set(name, fetcher, data, out_dir, log=log)
            n = len(read_jsonl(Path(data) / f'{name}.jsonl'))
            if status == 'there':
                print(f'data/hudoc/{name}.jsonl is already there, {n} documents, checksums ok', file=out)
            elif status == 'written':
                print(f'wrote data/hudoc/{name}.jsonl, {n} documents, checksums ok', file=out)
            else:
                code = 1
                for f in failures:
                    print(f, file=log)
                print(f'data/hudoc/{name}.jsonl not written: {len(failures)} of {n} documents failed', file=out)
    except StopFetch as e:
        print(str(e), file=log)
        code = 1
    print(f'{fetcher.requests} requests to HUDOC, {fetcher.busy} busy answers (429/503)', file=log)
    print(CREDIT, file=out)
    return code


# Loader

def merge_fetched(name, rows, path):
    """Put the fetched texts into label rows that have none; ValueError if the fetched file disagrees."""
    path = Path(path)
    if all('text' in r for r in rows) or not path.is_file():
        return rows
    try:
        fetched = read_jsonl(path)
    except (ValueError, UnicodeDecodeError):
        raise ValueError(mismatch_message(name))
    if [f.get('id') for f in fetched] != [r['id'] for r in rows]:
        raise ValueError(mismatch_message(name))
    merged = []
    for r, f in zip(rows, fetched):
        if 'text' not in r:
            text = f.get('text')
            if (not isinstance(text, str) or len(text) != r.get('text_length')
                    or sha256_text(text) != r.get('text_sha256')):
                raise ValueError(mismatch_message(name))
            r = {**r, 'text': text}
        merged.append(r)
    return merged
