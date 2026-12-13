"""The public test sets: registry, loaders and counting rules.

The repository holds no copy of these sets. A reader downloads each one from
its maker into one folder, with one subfolder per maker (`pii-arena`, `redact`,
`tonic-privacybench`, `pii-trace`, `spy`, `piibench`), and passes that folder as `--data`:

  python -m opamibench run <system> --public <set-id> --data <dir> -o runs/<system>-<set-id>.jsonl
  python -m opamibench score --public <set-id> --data <dir> runs/*.jsonl

score.py is not used for these sets. Each set is counted with the rule its
published figures used:

- `redact`: a gold span is fully hidden when it lies inside one merged mask
  span (the OpamiBench rule). Precision counts merged mask spans: those that
  overlap any gold span, over all merged mask spans.
- `alnum`: a gold span is fully hidden when every alphanumeric character in it
  is masked; spaces and punctuation inside the span do not count. No precision.
- `arena`: PII Arena's span normalisation, then every character of the gold
  span must be masked. Precision counts characters.

Types are ignored. Documents a system skipped are left out and counted, never
scored as empty, as in score.py.
"""
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

from .score import intervals, overlap, union

README_STEP = 'see "Run the public test sets" in README.md'
FIELDS = ('n_docs', 'gold_spans', 'fully_hidden', 'any_overlap', 'prec_hit', 'prec_total')
PRECISION_KIND = {'arena': 'characters', 'redact': 'mask spans', 'alnum': None}
GROUPS = ('all', 'en', 'other')


ARENA_SHA256 = {  # bench_sha256 of each part's bench.csv, from datasets/catalog.json at the pinned commit
    'nemotron-pii': 'cb0d0271e59249dd530bef9e681626fb1ee90cce326247d5b7bbc42b371e01dc',
    'ameau01': '8886698794f8444191abbbeaf8501d6860c9ca0b059aa87c3cd784d48d5fb167',
    'kiji-en': 'f6bbae4ca5327b7fc57a7db1a0f848432900cda68856cc92d5e95aa3be985bf9',
    'privy': '1d260f2afd12a906091c86aebef5dbaf4bca336e4d66cfb330b7cc3eb2b35035',
    'tonicai': '11db4676fe1b48fd00da2d6c89f2c7b74be4c526219abbce635234bc38692056',
    'nym-en': '08361ff1a0d4380a89f37045b041d3e604ebc61d7ebb287ae0cf17b595d48c66',
    'dialogpii-en': '08ee021a437cbdb6e2556de2dad686e5249eb9e670c9332d66199d3bde484aba',
    'kiji-multi': '2223b43dc4894e36e7a0f2a40e892596067644c5bfd7294f23deb32ce179a1f9',
    'nym-multi': '667ecddc72c43b3dc9333542652fcedfeb2eed93fb9087beadb1113a079dd50c',
    'dialogpii-multi': 'e6d0fe27b8b70046ded9edb3ff3492aaefff80fca71cf8af57f3f8f8dce5f2c6',
    'redact-multi': '8f2029fadbbc299edd3df78588c11b297059eb8cf854464faa8a476f977d129e',
}
_KIJI_LANG = {'Spanish': 'es', 'French': 'fr', 'German': 'de', 'Dutch': 'nl', 'Danish': 'da'}
_REDACT_LANG = {'EN': 'en', 'ES': 'es', 'FR': 'fr', 'FR_CA': 'fr', 'PT_BR': 'pt', 'PT_EU': 'pt'}


def arena_lang(part, row):
    """The language code the published run passed to each tool for one Arena row."""
    domain = row['domain']
    if part.endswith('-en') or part in ('nemotron-pii', 'ameau01', 'privy', 'tonicai'):
        return 'en'
    if part == 'kiji-multi':
        return _KIJI_LANG[domain]
    if part == 'nym-multi':
        return domain.lower() if domain != '?' else '?'
    if part == 'dialogpii-multi':
        code = row['id'].split('-')[1]
        return {'SP': 'es'}.get(code, code.lower())
    if part == 'redact-multi':
        return _REDACT_LANG.get(domain, domain.lower())
    raise KeyError(part)


def arena_loader(folder, set_id):
    """Rows of the Arena workspace a reader builds with Arena's own prep: <folder>/BENCH/<part>/bench.csv.

    Columns id, domain, text, entities (a JSON list of {start, end, type} in code points). Every gold span is kept.
    The document id is <part>:<csv id>.
    """
    csv.field_size_limit(1 << 30)
    for part, expected in PUBLIC_SETS[set_id]['parts'].items():
        path = folder / 'BENCH' / part / 'bench.csv'
        n = 0
        with open(path, newline='', encoding='utf-8') as f:
            for row in csv.DictReader(f):
                n += 1
                gold = [{'start': e['start'], 'end': e['end'], 'type': e['type']} for e in json.loads(row['entities'])]
                yield {'id': f"{part}:{row['id']}", 'part': part, 'lang': arena_lang(part, row),
                       'text': row['text'], 'gold': gold}
        if n != expected:
            print(f'warning: {path} has {n} rows, the published run had {expected}', file=sys.stderr)


def load_redact(folder, set_id):
    """REDACT's pii_benchmark_sample1000.json: a JSON list of records.

    record_id is not unique, so a record's id is its position in the list
    (`sample1000:0000`). Gold entities without a start are dropped.
    """
    data = json.loads((folder / 'pii_benchmark_sample1000.json').read_text(encoding='utf-8'))
    records = data if isinstance(data, list) else data['records']
    for i, rec in enumerate(records):
        code = rec['axes']['language']
        yield {'id': f'sample1000:{i:04d}', 'part': 'sample1000', 'lang': _REDACT_LANG.get(code, code.lower()),
               'text': rec['text'],
               'gold': [{'start': e['start'], 'end': e['end'], 'type': e.get('entity_type')}
                        for e in rec['entities'] if e.get('start') is not None]}


def load_tonic(folder, set_id):
    """Tonic PrivacyBench: every line of each human_annotations/*.jsonl file is one document.

    All 12 files hold documents (the `*_documents` files are separate sets of
    longer texts, not copies of their twins). Id: `<file stem>:<line from 1>`.
    Gold: every entry of `ground_truth_spans`, none dropped or merged.
    """
    for rel in PUBLIC_SETS[set_id]['files']:
        path = folder / rel
        with open(path, encoding='utf-8') as f:
            for n, line in enumerate(f, 1):
                row = json.loads(line)
                yield {'id': f'{path.stem}:{n}', 'part': path.stem, 'lang': 'en', 'text': row['text'],
                       'gold': [{'start': g['start'], 'end': g['end'], 'type': g['label']}
                                for g in row['ground_truth_spans']]}


def check_gold(set_id, doc_id, text, gold):
    """Stop with the document id when a gold span is not inside the text (a bad download, not a bad system)."""
    for g in gold:
        a, b = g['start'], g['end']
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= len(text):
            raise ValueError(f'{set_id}: document {doc_id}: gold span {[a, b]} is outside the text '
                             f'(length {len(text)})')


PII_TRACE_PARQUET_SHA256 = '1f37039ca2a9c7a93d7b755e1603d5192424c61e61fcbf2ce9405f26705fd670'


def load_pii_trace(folder, set_id):
    """PII-TRACE (Perplexity, 500 conversations): one document per user message, which is the unit its scorer scores.

    The set's scorer compares exact spans keyed (turn, source, start, end, label), and `start` and `end` are
    code-point offsets inside one message, not inside the conversation. A document is therefore one message, so
    the offsets are used as published and nothing is re-based. The 2,653 gold spans all sit in user messages; the
    assistant replies carry none, are context only and are not documents. A span in an assistant message, or in a
    turn that does not exist, stops the load. A conversation with no spans (50 of them) still yields its user
    messages as documents with no gold.

    Id: `<conversation id>:<turn>` (`trace-<uuid>:0`), no text. Part `conversations`. Language `en`.
    Reads data/train.jsonl, made from the pinned data/train.parquet by `python -m opamibench.prepare_sets
    pii-trace`, one conversation per line, as the parquet has it: {id, turns: [{turn, user, assistant}], spans}.
    """
    with open(folder / 'data' / 'train.jsonl', encoding='utf-8') as f:
        for line in f:
            conv = json.loads(line)
            by_turn = defaultdict(list)
            for s in conv['spans']:
                if s['source'] != 'user':
                    raise ValueError(f"{set_id}: conversation {conv['id']}: a gold span in a {s['source']!r} message "
                                     'is not supported (the pinned revision has none)')
                by_turn[s['turn']].append({'start': s['start'], 'end': s['end'], 'type': s['label']})
            known = {t['turn'] for t in conv['turns']}
            for t in by_turn:
                if t not in known:
                    raise ValueError(f"{set_id}: conversation {conv['id']}: gold span in missing turn {t}")
            for t in conv['turns']:
                doc_id = f"{conv['id']}:{t['turn']}"
                gold = by_turn.get(t['turn'], [])
                check_gold(set_id, doc_id, t['user'], gold)
                yield {'id': doc_id, 'part': 'conversations', 'lang': 'en', 'text': t['user'], 'gold': gold}


SPY_REVISION = '093be5a0235c9e15bc1c364f10ac48b9563de34c'
SPY_SHA256 = {  # files of the SPY checkout that prepare_sets reads, at SPY_REVISION
    'SPY.py': 'dfcaffb309dcd37549e240782cc56ffcc8bad052263533d5b215da0aeabb6032',
    'data/legal_questions_placeholders.jsonl': 'bb1337d1b289e3da63accc032d614330313fd700612792094a482266fcc389d9',
    'data/medical_consultations_placeholders.jsonl': '230f508921503c1ec6e352c420d639458d89c6cf658b9f0d8ea75bf014c6e15b',
}
PYARROW_MIN = (14, 0, 1)  # CVE-2023-47248
SPY_SEED = 42
SPY_FAKER = '40.69.0'
SPY_HINT = (f'SPY is generated, not downloaded: regenerate with SPY.py at commit {SPY_REVISION}, '
            f'seed {SPY_SEED}, Faker {SPY_FAKER} (python -m opamibench.prepare_sets spy)')


def spy_text(tokens, flags):
    """Text and token end offsets of one SPY row.

    SPY stores tokens, not text. Rule: a token is written as it is, and one space follows it when its
    trailing_whitespaces flag is true and the token does not already end in whitespace. Tokens in the
    placeholder files often carry their own trailing space, and the flag disagrees with that for about a
    fifth of them; this rule never writes two spaces and never drops a flagged one. Returns (text, [(start, end)])
    where each pair is the token's code-point range without its trailing whitespace.
    """
    out, pos, ranges = [], 0, []
    for tok, flag in zip(tokens, flags):
        ranges.append((pos, pos + len(tok.rstrip())))
        out.append(tok)
        pos += len(tok)
        if flag and not tok[-1:].isspace():
            out.append(' ')
            pos += 1
    return ''.join(out), ranges


def spy_gold(tags, ranges):
    """Entity spans from BIO tags: a B- tag opens a span, following I- tags of the same type extend it."""
    gold, cur = [], None
    for tag, (a, b) in zip(tags, ranges):
        kind = tag[2:]
        if tag.startswith('B-'):
            cur = {'start': a, 'end': b, 'type': kind.lower()}
            gold.append(cur)
        elif tag.startswith('I-') and cur is not None and cur['type'] == kind.lower():
            cur['end'] = b
        else:
            cur = None
    return gold


def load_spy(folder, set_id):
    """SPY medical consultations and legal questions, generated with SPY's own script (see SPY_HINT).

    Each line of <part>.jsonl is one document: tokens, trailing_whitespaces, ent_tags (BIO) and labels. The token
    data becomes text and code-point offsets with spy_text (the text is the tokens joined as described there) and
    spy_gold (a B- tag opens a span, I- tags of the same type extend it, the span runs from its first token's
    start to its last token's end, trailing whitespace excluded). Id: `<part>:<line from 1>`, no text.
    Language `en`. Types are the lower-cased tag names: name, email, phone_num, address, url, username, id_num.
    """
    for part in PUBLIC_SETS[set_id]['parts']:
        with open(folder / f'{part}.jsonl', encoding='utf-8') as f:
            for n, line in enumerate(f, 1):
                row = json.loads(line)
                doc_id = f'{part}:{n}'
                if not len(row['tokens']) == len(row['ent_tags']) == len(row['trailing_whitespaces']):
                    raise ValueError(f'{set_id}: document {doc_id}: tokens, ent_tags and trailing_whitespaces '
                                     'differ in length')
                text, ranges = spy_text(row['tokens'], row['trailing_whitespaces'])
                gold = spy_gold(row['ent_tags'], ranges)
                check_gold(set_id, doc_id, text, gold)
                yield {'id': doc_id, 'part': part, 'lang': 'en', 'text': text, 'gold': gold}


ARENA_LABELS = {  # the gold types each Arena part uses, read from the parts at the pinned commit
    'nemotron-pii': ['account_number', 'api_key', 'bank_routing_number', 'biometric_identifier',
                     'certificate_license_number', 'city', 'company_name', 'coordinate', 'country', 'county',
                     'credit_debit_card', 'customer_id', 'cvv', 'date_of_birth', 'device_identifier', 'email',
                     'employee_id', 'fax_number', 'first_name', 'health_plan_beneficiary_number', 'http_cookie',
                     'ipv4', 'ipv6', 'last_name', 'license_plate', 'mac_address', 'medical_record_number',
                     'national_id', 'password', 'phone_number', 'pin', 'postcode', 'ssn', 'state', 'street_address',
                     'swift_bic', 'tax_id', 'unique_id', 'url', 'user_name', 'vehicle_identifier'],
    'ameau01': ['email', 'emp_id', 'hostname', 'ip', 'location', 'person', 'phone', 'username'],
    'kiji': ['BUILDINGNUM', 'CITY', 'COMPANYNAME', 'COUNTRY', 'CREDITCARDNUMBER', 'DATEOFBIRTH', 'DOMAIN',
             'DRIVERLICENSENUM', 'EMAIL', 'FIRSTNAME', 'IBAN', 'IDCARDNUM', 'LICENSEPLATENUM', 'NATIONALID',
             'ORGANIZATION', 'PASSPORTID', 'PASSWORD', 'PHONENUMBER', 'REGION', 'SECURITYTOKEN', 'SSN', 'STATE',
             'STREET', 'SURNAME', 'TAXNUM', 'URL', 'USERNAME', 'ZIP'],
    'privy': ['COORDINATE', 'CREDIT_CARD', 'EMAIL_ADDRESS', 'IBAN_CODE', 'IMEI', 'IP_ADDRESS', 'LOCATION',
              'MAC_ADDRESS', 'ORGANIZATION', 'PASSWORD', 'PERSON', 'PHONE_NUMBER', 'URL', 'US_BANK_NUMBER',
              'US_DRIVER_LICENSE', 'US_ITIN', 'US_LICENSE_PLATE', 'US_PASSPORT', 'US_SSN'],
    'tonicai': ['EMAIL_ADDRESS', 'NAME_FAMILY', 'NAME_GIVEN', 'ORGANIZATION', 'USERNAME'],
    'nym': ['ACCOUNT_NUMBER', 'AGE', 'API_KEY', 'BUILDING_NUMBER', 'CITY', 'COMPANY_NAME', 'COUNTRY',
            'CREDIT_DEBIT_CARD', 'CUSTOMER_ID', 'CVV', 'DATE', 'DATE_OF_BIRTH', 'DRIVERS_LICENSE', 'EMAIL',
            'EMPLOYEE_ID', 'FAX_NUMBER', 'GENDER', 'GIVEN_NAME', 'GOVERNMENT_ID', 'IBAN', 'LICENSE_PLATE',
            'MAC_ADDRESS', 'MEDICAL_RECORD_NUMBER', 'PASSPORT', 'PASSWORD', 'PHONE', 'PIN', 'ROUTING_NUMBER',
            'SECONDARY_ADDRESS', 'SSN', 'STATE', 'STREET_ADDRESS', 'STREET_NAME', 'SURNAME', 'SWIFT_BIC', 'TAX_ID',
            'TIME', 'URL', 'USERNAME', 'ZIP_CODE'],
    'dialogpii': ['CODE', 'CODE_PHONE', 'CODE_URL', 'LOC_CITY', 'LOC_COUNTRY', 'LOC_HOUSENUMBER', 'LOC_OTHER',
                  'LOC_STREET', 'LOC_ZIP', 'ORG', 'PERSON', 'PERSON_EMAIL'],
}
REDACT_LABELS = [
    'Account_Statements', 'Address_Personal', 'Address_Work', 'Age', 'Allergy_Information',
    'Building_Badge_Card_Number', 'Business_Title', 'Citizenship_Status', 'City', 'Compensation_and_Salary',
    'Country_of_Residence', 'Credit_Card_Numbers', 'Crime', 'Customer_Reference_Number', 'Date_Time',
    'Date_of_Birth', 'Disciplinary_Action', 'Driving_License_Number', 'Emergency_Contact_Details',
    'Employee_ID_Number', 'First_Given_Name', 'Full_Name', 'Gender', 'Geolocation_Data', 'Last_Family_Name',
    'Location', 'Marital_Status', 'Medical_Information', 'National_Identification_Number', 'Nationality', 'Org_Name',
    'PEP_Status', 'Passport_Number', 'Password', 'Performance_Assessment', 'Personal_Email_Address',
    'Place_of_Birth', 'Political_Party', 'Preferred_Name', 'Professional_Background', 'Religion', 'Sex_Orientation',
    'Sickness_Day_Records', 'Social_Media_Identifiers', 'State', 'Static_IP_Address', 'Tax_Reference_Number',
    'Telephone_Numbers_Personal', 'Telephone_Numbers_Work', 'Trade_Union_Membership', 'Work_Email_Address']
TONIC_LABELS = ['ACCOUNT_NUMBER', 'EMAIL_ADDRESS', 'EMPLOYEE_ID', 'LOCATION_ADDRESS', 'NAME_FAMILY', 'NAME_GIVEN',
                'ORGANIZATION', 'PHONE_NUMBER', 'URL', 'USERNAME']
PII_TRACE_LABELS = ['account_number', 'private_address', 'private_date', 'private_email', 'private_person',
                    'other_pii', 'private_phone', 'private_url', 'secret']
SPY_LABELS = ['address', 'email', 'id_num', 'name', 'phone_num', 'url', 'username']


def arena_labels(parts):
    return sorted({l for p in parts for l in ARENA_LABELS[p]})


PIIBENCH_REVISION = '713f76a486e83c498ab173076abc9cca63918ae3'
PIIBENCH_TRAINED_ON = ['ai4privacy_300k', 'ai4privacy_400k']
PIIBENCH_PARTS = {'gretel_finance': 3874, 'nvidia_nemotron': 10000}
PIIBENCH_EXCLUDED = {
    'isotonic_pii_200k': 'probable ai4privacy pii-masking-200k mirror, overlaps training data',
    'conll2003': 'general NER labels, not a PII test',
    'few_nerd': 'general NER labels, not a PII test',
    'multinerd': 'general NER labels, not a PII test',
    'wikiann': 'general NER labels, not a PII test',
    'finer_139': 'general NER labels, not a PII test',
}
PIIBENCH_LABELS = ['account_number', 'account_pin', 'age', 'api_key', 'bank_routing_number', 'bban',
    'biometric_identifier', 'blood_type', 'certificate_license_number', 'city', 'company', 'company_name',
    'coordinate', 'country', 'county', 'credit_card_number', 'credit_card_security_code', 'credit_debit_card',
    'customer_id', 'cvv', 'date', 'date_of_birth', 'date_time', 'device_identifier', 'driver_license_number',
    'education_level', 'email', 'employee_id', 'employment_status', 'fax_number', 'first_name', 'gender',
    'health_plan_beneficiary_number', 'http_cookie', 'iban', 'ipv4', 'ipv6', 'language', 'last_name',
    'license_plate', 'local_latlng', 'mac_address', 'medical_record_number', 'name', 'national_id',
    'occupation', 'passport_number', 'password', 'phone_number', 'pin', 'political_view', 'postcode',
    'race_ethnicity', 'religious_belief', 'sexuality', 'ssn', 'state', 'street_address', 'swift_bic',
    'swift_bic_code', 'tax_id', 'time', 'unique_id', 'url', 'user_name', 'vehicle_identifier']
_UNALIGNED = ('', '[UNK]')


def _fold(text):
    """Lower-cased text without accents, and for each folded character the index of its source character."""
    out, idx = [], []
    for i, ch in enumerate(text):
        for c in unicodedata.normalize('NFD', ch.lower()):
            if not unicodedata.combining(c):
                out.append(c)
                idx.append(i)
    return ''.join(out), idx


def piibench_ranges(tokens, text):
    """Code-point range of each token inside text, or None for a token with no place in it ('' and '[UNK]').

    Tokens are searched in order, each after the end of the one before, on accent-folded lower-cased text
    Returns None for the whole list when a token cannot be found.
    """
    low, idx = _fold(text)
    pos, out = 0, []
    for tok in tokens:
        if tok in _UNALIGNED:
            out.append(None)
            continue
        piece = _fold(tok)[0]
        i = low.find(piece, pos) if piece else -1
        if i < 0:
            return None
        out.append((idx[i], idx[i + len(piece) - 1] + 1))
        pos = i + len(piece)
    return out


def piibench_gold(labels, ranges):
    """Spans from BIO labels: B- opens a span, following I- of the same type extend it (an I- with no open span opens one).

    A labelled token with no range makes the document unusable: returns None."""
    gold, cur = [], None
    for lab, rng in zip(labels, ranges):
        if lab == 'O':
            cur = None
            continue
        if rng is None:
            return None
        kind = lab[2:].lower()
        if lab.startswith('I-') and cur is not None and cur['type'] == kind:
            cur['end'] = rng[1]
        else:
            cur = {'start': rng[0], 'end': rng[1], 'type': kind}
            gold.append(cur)
    return gold


def load_piibench(folder, set_id):
    """PIIBench released test split (Pritesh Jha, arXiv 2604.15776), the two PII parts only.

    Reads data/test.jsonl (100,002 lines: tokens, labels (BIO), source, text). Each line is one document and its
    `source` is its part. Only nvidia_nemotron (10,000 documents, 83,498 gold spans) and gretel_finance (3,874
    documents, 23,992 gold spans) are yielded: 13,874 documents and 107,490 gold spans. Every other part is
    skipped, never yielded and never an error, so no score, pooled figure or breakdown row includes it: the
    `trained_on` parts ai4privacy_400k and ai4privacy_300k (Opami Protect trained on ai4privacy data and the
    overlap would inflate its figure) and the `excluded` parts, each with its reason in the registry
    (isotonic_pii_200k, a probable ai4privacy pii-masking-200k mirror; conll2003, few_nerd, multinerd, wikiann
    and finer_139, general NER labels and not a PII test).

    The release stores tokens and labels, and `text` is the source text (or the tokens joined by spaces).
    Offsets are made by piibench_ranges and piibench_gold: a span runs from its first token's start to its last
    token's end, in code points. Both parts are whitespace-split and label whole tokens, so a gold span can
    include punctuation stuck to a word. A document whose tokens cannot be placed in its text, or whose
    labelled token is '[UNK]', is left out and counted in one warning line (none in the pinned file). Orphan I-
    labels open a span. Id: `<part>:<line from 1 in test.jsonl>`, no text. Language: `en` for nvidia_nemotron;
    gretel_finance mixes languages and the file has no language field, so it is `und` (counted under "other").
    """
    skip = set(PUBLIC_SETS[set_id]['trained_on']) | set(PUBLIC_SETS[set_id].get('excluded', {}))
    english = PUBLIC_SETS[set_id]['english']
    dropped = Counter()
    with open(folder / 'data' / 'test.jsonl', encoding='utf-8') as f:
        for n, line in enumerate(f, 1):
            row = json.loads(line)
            part = row['source']
            if part in skip:
                continue
            doc_id = f'{part}:{n}'
            if part not in PUBLIC_SETS[set_id]['parts']:
                raise ValueError(f'{set_id}: document {doc_id}: unknown part {part!r}')
            if len(row['tokens']) != len(row['labels']):
                raise ValueError(f'{set_id}: document {doc_id}: tokens and labels differ in length')
            ranges = piibench_ranges(row['tokens'], row['text'])
            gold = piibench_gold(row['labels'], ranges) if ranges is not None else None
            if gold is None:
                dropped[part] += 1
                continue
            check_gold(set_id, doc_id, row['text'], gold)
            yield {'id': doc_id, 'part': part, 'lang': 'en' if part in english else 'und',
                   'text': row['text'], 'gold': gold}
    if dropped:
        print(f'warning: {set_id}: {sum(dropped.values())} documents left out because their tokens do not fit '
              f'their text ({", ".join(f"{k} {v}" for k, v in sorted(dropped.items()))})', file=sys.stderr)


ARENA = {
    'maker': 'PII Arena (Quakeer444), MIT License',
    'url': 'https://github.com/Quakeer444/pii-arena',
    'revision': '1aa2c3f52d5bdf05f600a7843ffc230fd87badcb',
    'access': 'clone PII Arena at the pinned commit and build each part with its own prep scripts',
    'rule': 'arena',
    'folder': 'pii-arena',
}


def arena_files(parts):
    return {f'BENCH/{p}/bench.csv': ARENA_SHA256[p] for p in parts}


# Each entry: name, maker, url, revision, access (the download step), rule, folder
# (subfolder of --data), files ({path inside folder: pinned sha256, or None where
# no pin exists}), parts ({part: rows}), rows (total) and loader(folder, set_id),
# which yields documents {id, part, lang, text, gold: [{start, end, type}]}.
# labels: every gold type the set's loader can yield (the check in tests/test_id_types.py uses it).
# Optional fields: trained_on (list of parts left out because Opami Protect was trained on them, default empty;
# on `piibench` these are source parts the loader never yields), excluded ({part: reason}, parts left out for
# another reason, same meaning: the loader never yields them, default empty) and
# hash_hint (text appended to the sha256 warning line, default empty).
PUBLIC_SETS = {
    'pii-arena-en': {
        **ARENA, 'name': 'PII Arena English',
        'files': arena_files(['nemotron-pii', 'ameau01', 'kiji-en', 'privy', 'tonicai', 'nym-en', 'dialogpii-en']),
        'parts': {'nemotron-pii': 1491, 'ameau01': 1452, 'kiji-en': 1000, 'privy': 1500, 'tonicai': 1500,
                  'nym-en': 734, 'dialogpii-en': 147},
        'rows': 7824,
        'labels': arena_labels(['nemotron-pii', 'ameau01', 'kiji', 'privy', 'tonicai', 'nym', 'dialogpii']),
        'loader': arena_loader,
    },
    'pii-arena-multi': {
        **ARENA, 'name': 'PII Arena multilingual',
        'access': ARENA['access'] + '; the redact-multi part needs REDACT access on Hugging Face first',
        'files': arena_files(['kiji-multi', 'nym-multi', 'dialogpii-multi', 'redact-multi']),
        'parts': {'kiji-multi': 1000, 'nym-multi': 1500, 'dialogpii-multi': 500, 'redact-multi': 1000},
        'rows': 4000,
        'labels': arena_labels(['kiji', 'nym', 'dialogpii']) + REDACT_LABELS,
        'loader': arena_loader,
    },
    'redact': {
        'name': 'REDACT',
        'maker': 'REDACT PII Benchmark (guneeshv), Hugging Face',
        'url': 'https://huggingface.co/datasets/guneeshv/REDACT-PII-Benchmark',
        'revision': '1d7fef611cbaad42ba19666e7d7238ed45b264dd',
        'access': 'request access on the Hugging Face dataset page and accept its terms, then download the pinned revision',
        'rule': 'redact',
        'folder': 'redact',
        'files': {'pii_benchmark_sample1000.json': '754f562ce9c3c5b7b663f1ba6127c38a31d93f5631d38364341cb727936234c6'},
        'parts': {'sample1000': 1000},
        'rows': 1000,
        'labels': REDACT_LABELS,
        'loader': load_redact,
    },
    'tonic-privacybench': {
        'name': 'Tonic PrivacyBench v2.5',
        'maker': 'Tonic.ai, Hugging Face',
        'url': 'https://huggingface.co/datasets/TonicAI/Privacy-Bench',
        'revision': 'a79d9e80c5ee68f5dd79da8452e5eb1e1ba97a1e',
        'access': 'download the pinned revision from Hugging Face; the 12 files under human_annotations/ are used',
        'rule': 'alnum',
        'folder': 'tonic-privacybench',
        'files': {
            'human_annotations/daniel_lincoln_financial_group.jsonl': '636edc46282ad825befd08d3ba8af349ff83fdca40092a04be59f94afdadd766',
            'human_annotations/daniel_lincoln_financial_group_documents.jsonl': 'a8772aa95ea111151ceec477115ea600ed5a236ff2a403a26d44374a23842c45',
            'human_annotations/isabella_chipotle.jsonl': '6cb23493a26dcda01c480d883d8ab412e3fdee91e9b8e664f62e38231dd7e1f0',
            'human_annotations/isabella_chipotle_documents.jsonl': '0ce636c418a2d0460bc8963a9a4626f120a234d41abac5f2c7e3c6cbc45d800d',
            'human_annotations/megan_donovan_eli_lilly.jsonl': 'b556e3eb6fbf13a529e4e814ad4feffa78b641ffc734dfe3b42f242cf5bab814',
            'human_annotations/megan_donovan_eli_lilly_documents.jsonl': 'b581f7ac665738c71f7d7a5fc5fc4162f71f2232bdfecc0c6e736b82132e19b5',
            'human_annotations/morgan_morgan_stanley.jsonl': '2ed6f67b8c61bb9d4f7f302d00f3f688b0d59dc5dcf6b223d56fe194e8f6e956',
            'human_annotations/morgan_morgan_stanley_documents.jsonl': 'a7457fba729b05a3bdc27f3eb51acb0684debc2d13fdb0ce0bbe298e9310c870',
            'human_annotations/nora_caterpillar.jsonl': 'e8675c0e8701adf1c85be5ca445bf5e8081d459705244cd7668db14a7598f359',
            'human_annotations/nora_caterpillar_documents.jsonl': '3b924b3fbca60f9251db76023a6b45e302fa455592f70e7f4c073403dc7b649a',
            'human_annotations/renee_tyson_foods.jsonl': '976552b51eaef7399a62e724f13cf922970f47904965ef1fe016723b912460b3',
            'human_annotations/renee_tyson_foods_documents.jsonl': 'e05624d45f538234211aebb699215c54c62d8279fc0854873f05dbcac19435c0',
        },
        'parts': {
            'daniel_lincoln_financial_group': 876,
            'daniel_lincoln_financial_group_documents': 116,
            'isabella_chipotle': 759,
            'isabella_chipotle_documents': 109,
            'megan_donovan_eli_lilly': 945,
            'megan_donovan_eli_lilly_documents': 88,
            'morgan_morgan_stanley': 933,
            'morgan_morgan_stanley_documents': 125,
            'nora_caterpillar': 814,
            'nora_caterpillar_documents': 115,
            'renee_tyson_foods': 871,
            'renee_tyson_foods_documents': 103,
        },
        'rows': 5854,
        'labels': TONIC_LABELS,
        'loader': load_tonic,
    },
    'pii-trace': {
        'name': 'PII-TRACE',
        'maker': 'Perplexity AI (PII-TRACE, 500 conversations), Hugging Face, MIT in the dataset files',
        'url': 'https://huggingface.co/datasets/perplexity-ai/PII-TRACE',
        'revision': '1c3eb67bbd43e8571b4433a9d3d76271f9970eb9',
        'access': ('download data/train.parquet at the pinned revision (sha256 ' + PII_TRACE_PARQUET_SHA256 + '), then '
                   'run `python -m opamibench.prepare_sets pii-trace <train.parquet> <data>/pii-trace` (needs pyarrow 14.0.1 or later) '
                   'to write data/train.jsonl'),
        'rule': 'redact',
        'folder': 'pii-trace',
        'files': {'data/train.jsonl': '122bba28d8198656ed672c34e9296bddea74bdcccbf7c3753257d5f6110f57eb'},
        'parts': {'conversations': 2250},
        'rows': 2250,
        'labels': PII_TRACE_LABELS,
        'loader': load_pii_trace,
        'hash_hint': 'data/train.jsonl must be made from the parquet with sha256 ' + PII_TRACE_PARQUET_SHA256,
    },
    'spy': {
        'name': 'SPY (medical consultations and legal questions)',
        'maker': 'SPY (Savkin, Ionov, Konovalov; mks-logic), Hugging Face, CC BY 4.0',
        'url': 'https://huggingface.co/datasets/mks-logic/SPY',
        'revision': SPY_REVISION,
        'access': (f'check out the pinned revision {SPY_REVISION}, then run `python -m opamibench.prepare_sets spy <checkout> {SPY_SEED} '
                   f'<data>/spy` with Faker {SPY_FAKER} (needs faker, pandas, tqdm, datasets); it runs SPY.py as shipped '
                   f'with seed {SPY_SEED}'),
        'rule': 'redact',
        'folder': 'spy',
        'files': {
            'legal_questions.jsonl': 'c364f0e42f1aa06f8fd99f749d5d50f58224871a826fcec134bafaee1f923c2b',
            'medical_consultations.jsonl': '32dbf22d2ae02f5565d546b04a25c592d96f5bfc60d7bc294ba31fe249866af6',
        },
        'parts': {'medical_consultations': 4491, 'legal_questions': 4197},
        'rows': 8688,
        'labels': SPY_LABELS,
        'loader': load_spy,
        'hash_hint': SPY_HINT,
    },
    'piibench': {
        'name': 'PIIBench (PII parts: nvidia_nemotron, gretel_finance)',
        'maker': 'PIIBench (Pritesh Jha, arXiv 2604.15776), Hugging Face, Apache 2.0 on the dataset; the parts keep their own licences',
        'url': 'https://huggingface.co/datasets/Pritesh-2711/pii-bench',
        'revision': PIIBENCH_REVISION,
        'access': ('download data/test.jsonl at the pinned revision into piibench/data/; the loader yields only the '
                   'nvidia_nemotron and gretel_finance lines and skips the rest'),
        'rule': 'redact',
        'folder': 'piibench',
        'files': {'data/test.jsonl': '5530244cd2322331dc968494094bf36c0785e75afa5c1ba59ec62a948bc9ed2c'},
        'parts': PIIBENCH_PARTS,
        'rows': sum(PIIBENCH_PARTS.values()),
        'labels': PIIBENCH_LABELS,
        'loader': load_piibench,
        'trained_on': PIIBENCH_TRAINED_ON,
        'excluded': PIIBENCH_EXCLUDED,
        'english': ['nvidia_nemotron'],
    },
}


class PublicDocs(dict):
    """{(set, id): doc}, plus data_matches_published: False when a pinned file differs."""
    data_matches_published = True


def sha256_check(path, expected, hint=''):
    """True when the file's sha256 is `expected`; otherwise one warning line on stderr and False.

    A non-empty hint is appended to the same line."""
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            h.update(block)
    if h.hexdigest() == expected.lower():
        return True
    print(f'warning: {path} differs from the file of the published run (sha256 {h.hexdigest()}, '
          f'expected {expected}); scores may not match the published figures'
          + (f'; {hint}' if hint else ''), file=sys.stderr)
    return False


def missing(set_id, path):
    """The SystemExit for a data file or folder that is not there."""
    spec = PUBLIC_SETS[set_id]
    return SystemExit(f"{set_id}: {path} not found. Download {spec['name']} from {spec['url']} "
                      f"({spec['access']}) into {spec['folder']}/ under --data; {README_STEP}.")


def load_public(set_id, data_dir):
    """Documents of one public set from the reader's download, in the shape of score.load_data."""
    if set_id not in PUBLIC_SETS:
        raise ValueError(f'unknown public set {set_id!r}; known: {", ".join(PUBLIC_SETS)}')
    spec = PUBLIC_SETS[set_id]
    folder = Path(data_dir) / spec['folder']
    if not folder.is_dir():
        raise missing(set_id, folder)
    docs = PublicDocs()
    for rel, expected in spec['files'].items():
        path = folder / rel
        if not path.is_file():
            raise missing(set_id, path)
        if expected and not sha256_check(path, expected, spec.get('hash_hint', '')):
            docs.data_matches_published = False
    for d in spec['loader'](folder, set_id):
        doc = {**d, 'set': set_id}
        doc.setdefault('complete_labels', True)
        doc.setdefault('clean_control', False)
        key = (set_id, doc['id'])
        if key in docs:
            raise ValueError(f'{set_id}: duplicate document id {doc["id"]!r}')
        docs[key] = doc
    return docs


def _gold(g):
    if isinstance(g, dict):
        return (g['start'], g['end']), g.get('type')
    return tuple(g[:2]), None


_WORD = re.compile(r'\w+')


def arena_norm(text, spans):
    """PII Arena's `norm` (benchmark/score.py): trim whitespace, widen to whole \\w+ words, merge same-label spans
    that are at most 1 apart. spans: [(start, end, label)] within the text. Returns [(start, end, label)]."""
    words = [m.span() for m in _WORD.finditer(text)]
    out = []
    for a, b, label in spans:
        while a < b and text[a].isspace():
            a += 1
        while b > a and text[b - 1].isspace():
            b -= 1
        if a >= b:
            continue
        for wa, wb in words:
            if wa < b and wb > a:
                a, b = min(a, wa), max(b, wb)
        out.append([a, b, label])
    out.sort()
    merged = []
    for a, b, label in out:
        if merged and label == merged[-1][2] and a - merged[-1][1] <= 1:
            merged[-1][1] = max(merged[-1][1], b)
        else:
            merged.append([a, b, label])
    return [tuple(x) for x in merged]


def _count_arena(text, gold, spans):
    """Arena counting: normalise both sides (predictions untyped, so one label), then count characters."""
    gs = arena_norm(text, [(a, b, t) for (a, b), t in gold])
    ps = arena_norm(text, [(a, b, None) for a, b in spans])
    pc = {i for a, b, _ in ps for i in range(a, b)}
    gc = {i for a, b, _ in gs for i in range(a, b)}
    tp = len(gc & pc)
    return Counter(n_docs=1, gold_spans=len(gs),
                   fully_hidden=sum(all(i in pc for i in range(a, b)) for a, b, _ in gs),
                   any_overlap=sum(any(i in pc for i in range(a, b)) for a, b, _ in gs),
                   prec_hit=tp, prec_total=len(pc))


def count_public(rule, text, gold, spans):
    """Counts for one document. gold: [{start, end, type}] or [(start, end)]; spans: predicted [(start, end)].

    Raises ValueError for a span outside the text, as score.py does.
    """
    n = len(text)
    pairs = [_gold(g) for g in gold]
    mentions = intervals([p for p, _ in pairs], n)
    masked = union(intervals(spans, n))
    if rule == 'arena':
        return _count_arena(text, pairs, [tuple(sp) for sp in spans])
    if rule == 'redact':
        hidden = sum(any(a <= s and e <= b for a, b in masked) for s, e in mentions)
        prec_hit = sum(any(max(a, s) < min(b, e) for s, e in mentions) for a, b in masked)
        prec_total = len(masked)
    elif rule == 'alnum':
        # A gold span with no letter or digit has nothing to check, so it counts as fully hidden
        # (all() of nothing), as in the internal code; it still counts as a gold span.
        on = bytearray(n)
        for a, b in masked:
            on[a:b] = b'\x01' * (b - a)
        hidden = sum(all(on[i] for i in range(s, e) if text[i].isalnum()) for s, e in mentions)
        prec_hit = prec_total = 0
    else:
        raise ValueError(f'unknown counting rule {rule!r}')
    return Counter(n_docs=1, gold_spans=len(mentions), fully_hidden=hidden,
                   any_overlap=sum(overlap([m], masked) > 0 for m in mentions),
                   prec_hit=prec_hit, prec_total=prec_total)


def _row(set_id, group, part, c, expected, skipped):
    ratio = lambda a, b: a / b if b else None
    kind = PRECISION_KIND[PUBLIC_SETS[set_id]['rule']]
    return {'set': set_id, 'part': part, 'language_group': group, 'n_docs': c['n_docs'], 'expected_docs': expected,
            'status': 'complete' if not skipped else 'partial',
            'fully_hidden_share': ratio(c['fully_hidden'], c['gold_spans']),
            'any_overlap_found_share': ratio(c['any_overlap'], c['gold_spans']),
            'precision': ratio(c['prec_hit'], c['prec_total']) if kind else None,
            'precision_kind': kind, 'counts': {k: c[k] for k in FIELDS}}


def score_public(preds, docs):
    """Rows per set and language group (all / en / other), then per part (language group all).

    A row is "complete" only when every document in it has a prediction.
    """
    unknown = set(preds) - set(docs)
    if unknown:
        raise ValueError(f'{len(unknown)} predictions match no document, e.g. {sorted(unknown)[0]}')
    present = {s for s, _ in preds}
    counts, expected, skipped = defaultdict(Counter), Counter(), Counter()
    for key, doc in docs.items():
        if key[0] not in present:
            continue
        name = doc['set']
        groups = [(name, 'all', None), (name, 'en' if doc['lang'] == 'en' else 'other', None)]
        if doc.get('part') is not None:
            groups.append((name, 'all', doc['part']))
        for g in groups:
            expected[g] += 1
        p = preds.get(key)
        if p is None or 'spans' not in p:
            for g in groups:
                skipped[g] += 1
            continue
        c = count_public(PUBLIC_SETS[name]['rule'], doc['text'], doc['gold'], [tuple(s[:2]) for s in p['spans']])
        for g in groups:
            counts[g] += c
    order = lambda g: (g[0], g[2] is not None, g[2] or '', GROUPS.index(g[1]))
    return [_row(s, group, part, counts[(s, group, part)], expected[(s, group, part)], skipped[(s, group, part)])
            for s, group, part in sorted(expected, key=order)]


def gold_flags(rule, text, gold, spans):
    """One (type, fully_hidden, any_overlap) per counted gold span of one document, with the rule of count_public.

    The flags add up to the gold_spans, fully_hidden and any_overlap that count_public gives. Under `arena`
    the spans are the normalised ones and keep the label of the span they came from.
    """
    n = len(text)
    pairs = [_gold(g) for g in gold]
    mentions = intervals([p for p, _ in pairs], n)
    masked = union(intervals(spans, n))
    if rule == 'arena':
        norm = arena_norm(text, [(a, b, t) for (a, b), t in pairs])
        ps = arena_norm(text, [(a, b, None) for a, b in spans])
        pc = {i for a, b, _ in ps for i in range(a, b)}
        return [(t, all(i in pc for i in range(a, b)), any(i in pc for i in range(a, b))) for a, b, t in norm]
    types = [t for _, t in pairs]
    if rule == 'redact':
        hidden = [any(a <= s and e <= b for a, b in masked) for s, e in mentions]
    elif rule == 'alnum':
        on = bytearray(n)
        for a, b in masked:
            on[a:b] = b'\x01' * (b - a)
        hidden = [all(on[i] for i in range(s, e) if text[i].isalnum()) for s, e in mentions]
    else:
        raise ValueError(f'unknown counting rule {rule!r}')
    return [(t, h, overlap([m], masked) > 0) for t, h, m in zip(types, hidden, mentions)]


BY = ('lang', 'type')


def _by_row(set_id, group, key, lang, c, n_docs, expected, skipped, with_precision):
    ratio = lambda a, b: a / b if b else None
    kind = PRECISION_KIND[PUBLIC_SETS[set_id]['rule']] if with_precision else None
    row = {'set': set_id, 'group': group, 'key': key}
    if lang is not None:
        row['lang'] = lang
    row.update({'n_docs': n_docs, 'expected_docs': expected, 'status': 'partial' if skipped else 'complete',
                'gold_spans': c['gold_spans'], 'fully_hidden': c['fully_hidden'],
                'missed': c['gold_spans'] - c['fully_hidden'], 'any_overlap': c['any_overlap'],
                'fully_hidden_share': ratio(c['fully_hidden'], c['gold_spans']),
                'any_overlap_found_share': ratio(c['any_overlap'], c['gold_spans']),
                'precision': ratio(c['prec_hit'], c['prec_total']) if kind else None,
                'precision_kind': kind if with_precision else None})
    return row


def score_by(preds, docs, by):
    """Extra rows for `--by`: group `lang` (key: language code) and `type` (key: the set's own label, plus `lang`
    when the set has more than one language). Documents without a prediction are left out and make their row partial.
    Returns (rows, notes); notes are lines for stderr."""
    present = {s for s, _ in preds}
    sets = [s for s in dict.fromkeys(k[0] for k in docs) if s in present]
    rows, notes = [], []
    for name in sets:
        rule = PUBLIC_SETS[name]['rule']
        mine = [(k, d) for k, d in docs.items() if k[0] == name]
        langs = sorted({d['lang'] for _, d in mine})
        typed = any(_gold(g)[1] is not None for _, d in mine for g in d['gold'])
        lang_c, lang_n, lang_e, lang_s = defaultdict(Counter), Counter(), Counter(), Counter()
        type_c, type_docs, type_e, type_s = defaultdict(Counter), defaultdict(set), defaultdict(set), defaultdict(set)
        for key, doc in mine:
            lang = doc['lang']
            lang_e[lang] += 1
            kinds = {(_gold(g)[1], lang if len(langs) > 1 else None) for g in doc['gold']}
            for k in kinds:
                type_e[k].add(key)
            p = preds.get(key)
            if p is None or 'spans' not in p:
                lang_s[lang] += 1
                for k in kinds:
                    type_s[k].add(key)
                continue
            spans = [tuple(s[:2]) for s in p['spans']]
            lang_c[lang] += count_public(rule, doc['text'], doc['gold'], spans)
            lang_n[lang] += 1
            for t, hidden, any_ in gold_flags(rule, doc['text'], doc['gold'], spans):
                k = (t, lang if len(langs) > 1 else None)
                type_c[k]['gold_spans'] += 1
                type_c[k]['fully_hidden'] += hidden
                type_c[k]['any_overlap'] += any_
                type_docs[k].add(key)
        if 'lang' in by:
            for lang in langs:
                rows.append(_by_row(name, 'lang', lang, None, lang_c[lang], lang_n[lang], lang_e[lang],
                                    lang_s[lang], True))
        if 'type' in by:
            if not typed:
                notes.append(f'{name}: the gold has no type, so no type rows')
                continue
            order = lambda k: (k[0] is None, str(k[0]), k[1] or '')
            for k in sorted(type_e, key=order):
                rows.append(_by_row(name, 'type', k[0], k[1], type_c[k], len(type_docs[k]), len(type_e[k]),
                                    len(type_s[k]), False))
    return rows, notes
