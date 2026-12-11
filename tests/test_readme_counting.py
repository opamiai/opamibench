import argparse
import re
import unittest
from pathlib import Path

from opamibench import __main__ as cli
from opamibench import public

README = Path(__file__).resolve().parent.parent / 'README.md'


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


if __name__ == '__main__':
    unittest.main()
