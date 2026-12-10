"""results/id-types.json maps set labels to shared ID-type names; every entry must name a declared label."""
import json
import unittest
from pathlib import Path

from opamibench.public import PUBLIC_SETS

ROOT = Path(__file__).resolve().parent.parent
ENTRIES = json.loads((ROOT / 'results' / 'id-types.json').read_text(encoding='utf-8'))


class IdTypes(unittest.TestCase):
    def test_every_set_declares_labels(self):
        for set_id, spec in PUBLIC_SETS.items():
            self.assertTrue(spec.get('labels'), set_id)
            self.assertEqual(len(spec['labels']), len(set(spec['labels'])), set_id)

    def test_entries_are_well_formed(self):
        for e in ENTRIES:
            self.assertLessEqual({'set', 'label', 'id_type'}, set(e), e)
            self.assertLessEqual(set(e), {'set', 'label', 'lang', 'id_type'}, e)
            self.assertIsInstance(e['id_type'], str, e)
            self.assertTrue(e['id_type'].strip(), f'no id_type: {e}')

    def test_labels_are_declared(self):
        for e in ENTRIES:
            self.assertIn(e['set'], PUBLIC_SETS, e)
            self.assertIn(e['label'], PUBLIC_SETS[e['set']]['labels'], e)

    def test_no_duplicates_or_contact_details(self):
        keys = [(e['set'], e['label'], e.get('lang')) for e in ENTRIES]
        self.assertEqual(len(keys), len(set(keys)))
        for e in ENTRIES:
            low = e['label'].lower()
            self.assertFalse('email' in low or 'phone' in low or 'telephone' in low, e)

    def test_each_existing_set_has_identifiers_mapped(self):
        self.assertEqual({e['set'] for e in ENTRIES}, set(PUBLIC_SETS))


if __name__ == '__main__':
    unittest.main()
