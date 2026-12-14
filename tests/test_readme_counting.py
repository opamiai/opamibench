import argparse
import json
import re
import unittest
from pathlib import Path

from opamibench import __main__ as cli
from opamibench import public

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / 'README.md'
NOTE_TRACE = ROOT / 'notes' / 'pii-trace.md'
PUBLIC_SETS_JSON = ROOT / 'results' / 'public-sets.json'

# Display name in the README tables -> key in results/public-sets.json.
LABEL_TO_KEY = {
    'Opami Protect (protect-v1)': 'opami-protect',
    'GLiNER multi-PII (urchade)': 'urchade',
    'bards.ai EU PII v1': 'bardsai',
    'bards.ai EU PII v3': 'bardsai-v3',
    'Presidio, ORG kept': 'presidio-org',
    'Presidio': 'presidio',
    'NuNER Zero': 'nuner',
}


def our_run_labels(text):
    return [
        line.split('|')[1].strip()
        for line in text.splitlines()
        if line.startswith('|') and line.rstrip().endswith('| our run |')
    ]


class ReadmeCounting(unittest.TestCase):
    def test_every_set_in_counting_section(self):
        text = README.read_text(encoding='utf-8')
        start = text.index('### How a set is counted')
        m = re.search(r'^### ', text[start + 4:], re.M)
        section = text[start:start + 4 + m.start()] if m else text[start:]
        for set_id in public.PUBLIC_SETS:
            self.assertIn(f'`{set_id}`', section, set_id)

    def test_data_help_names_every_folder(self):
        parser = argparse.ArgumentParser()
        cli.add_public(parser)
        action = next(a for a in parser._actions if '--data' in a.option_strings)
        for folder in {s['folder'] for s in public.PUBLIC_SETS.values()}:
            self.assertIn(folder, action.help)

    def check_labels(self, text, set_id):
        data = json.loads(PUBLIC_SETS_JSON.read_text(encoding='utf-8'))['results'][set_id]
        labels = our_run_labels(text)
        self.assertTrue(labels, set_id)
        keys = []
        for label in labels:
            self.assertIn(label, LABEL_TO_KEY, f'{set_id}: unknown label {label}')
            keys.append(LABEL_TO_KEY[label])
        self.assertEqual(sorted(keys), sorted(data), f'{set_id}: labels do not match data keys')

    def test_other_benchmarks_labels_match_data_keys(self):
        text = README.read_text(encoding='utf-8')
        start = text.index("## Other people's benchmarks")
        end = text.index('## Score the published run yourself')
        section = text[start:end]
        for heading, set_id in (('### PII-TRACE', 'pii-trace'), ('### SPY', 'spy')):
            sub = section[section.index(heading):]
            nxt = re.search(r'^###? ', sub[4:], re.M)
            sub = sub[:4 + nxt.start()] if nxt else sub
            self.check_labels(sub, set_id)

    def test_pii_trace_note_labels_match_data_keys(self):
        self.check_labels(NOTE_TRACE.read_text(encoding='utf-8'), 'pii-trace')


if __name__ == '__main__':
    unittest.main()
