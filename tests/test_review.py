import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / 'scripts/verify.py'


class Review(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.src = Path(tmp.name) / 'fee.js'
        self.case = self.src.with_suffix('.json')
        self.spec = json.loads((ROOT / 'tests/case.json').read_text())
        self.requested = ['claude', 'gpt']
        self.src.write_bytes((ROOT / 'tests/fee.js').read_bytes())

    def change(self, code):
        self.source('function charge(n){' + code + '}')

    def source(self, text):
        self.src.write_text(text)
        revision = hashlib.sha256(self.src.read_bytes()).hexdigest()
        for row in [self.spec, *self.spec['reviews']]:
            row['revision'] = revision

    def check(self, expected, command='check', literal_zero=False):
        packet = json.dumps(self.spec)
        self.case.write_text(packet.replace('[-0.0]', '[-0]') if literal_zero else packet)
        before = {p: p.read_bytes() for p in self.src.parent.iterdir()}
        flags = [] if self.requested is None else ['--panel', ','.join(self.requested)]
        run = subprocess.run([sys.executable, '-IB', str(SCRIPT), command, str(self.src),
                              str(self.case), *flags], capture_output=True, timeout=22,
                             env={'CANARY': 'secret-test-marker'})
        self.assertEqual(before, {p: p.read_bytes() for p in self.src.parent.iterdir()})
        self.assertNotIn(b'secret-test-marker', run.stdout + run.stderr)
        self.assertEqual(run.returncode, 2 if expected == 'blocked' else 0, run.stdout)
        value = json.loads(run.stdout)
        self.assertEqual(value['status'], expected)
        return value

    def add_grok(self):
        self.requested = ['claude', 'gpt', 'grok']
        self.spec['panel'] = self.requested.copy()
        self.spec['reviews'].append(dict(self.spec['reviews'][0], family='grok'))

    def test_three_with_neutral_reviewer(self):
        self.requested = ['claude', 'gpt', 'grok']
        self.spec = json.loads((ROOT / 'tests/panel.json').read_text())
        self.check('reproduced')
        self.spec['reviews'][1]['decision'] = 'review'
        self.check('blocked')

    def test_four_families(self):
        self.add_grok()
        self.requested.append('gemini')
        self.spec['panel'].append('gemini')
        self.spec['reviews'].append(dict(self.spec['reviews'][0], family='gemini', decision='review'))
        self.check('reproduced')

    def test_three_families(self):
        self.add_grok()
        result = self.check('reproduced')
        self.assertEqual(result['families'], ['claude', 'gpt', 'grok'])

    def test_grok_pair_and_author(self):
        self.requested = ['claude', 'grok']
        self.spec['panel'] = self.requested.copy()
        self.spec['author'] = 'grok'
        self.spec['reviews'][1]['family'] = 'grok'
        self.check('reproduced')

    def test_panel_must_be_complete(self):
        self.add_grok()
        self.spec['panel'].reverse()
        self.check('reproduced')
        self.spec['reviews'].pop()
        self.check('blocked')

    def test_no_case_panel(self):
        del self.spec['panel']
        self.assertIn('missing case panel', self.check('blocked')['reason'])

    def test_no_original_list(self):
        self.requested = None
        self.assertIn('--panel', self.check('blocked')['reason'])

    def test_shortened_case_and_reviews(self):
        self.requested.append('grok')
        self.assertIn('original request', self.check('blocked')['reason'])

    def test_substituted_reviewer(self):
        self.add_grok()
        self.spec['panel'][2] = 'gemini'
        self.spec['reviews'][2]['family'] = 'gemini'
        self.check('blocked')

    def test_duplicate_requested(self):
        self.requested.append('gpt')
        self.check('blocked')

    def test_invalid_case_panel(self):
        for panel in [[], None, 'claude,gpt', ['gpt', 'gpt'], ['gpt'], ['gpt', 'unknown']]:
            with self.subTest(panel=panel):
                self.spec['panel'] = panel
                self.check('blocked')

    def test_legacy_comments(self):
        for comment in ['<!-- note', '--> end']:
            with self.subTest(comment=comment):
                self.source(comment + '\nfunction charge(n){return n*2}')
                self.assertEqual(self.check('reproduced')['evidence']['probe']['observed'], [4]*3)

    def test_legacy_comment_preserves_strict(self):
        self.source('<!-- note\n"use strict";\n--> end\nfunction charge(n){n=1;return arguments[0]*2}')
        self.spec['probe']['expected'] = 4
        self.check('not_reproduced')

    def test_legacy_comment_cannot_declare(self):
        self.source('<!-- function charge(n)\nconst charge = n => n*2;')
        self.check('blocked')

    def test_duplicate_family_in_three(self):
        self.add_grok()
        self.spec['reviews'][2]['family'] = 'gpt'
        self.check('blocked')

    def test_stale_third_review(self):
        self.add_grok()
        self.spec['reviews'][2]['revision'] = 'old'
        self.check('blocked')

    def test_equivalent_number(self):
        self.spec['probe']['args'] = [1.0]
        self.assertEqual(self.check('blocked')['reason'], 'need distinct inputs')

    def test_boolean_is_not_number(self):
        self.change('return n === true ? 3 : 2;')
        self.spec['probe'] = dict(args=[True], expected=3)
        self.check('not_reproduced')

    def test_signed_zero_literal(self):
        self.change('return Object.is(n,-0);')
        self.spec['control']['expected'] = False
        self.spec['probe'] = dict(args=[-0.0], expected=True)
        self.check('not_reproduced', literal_zero=True)

    def test_signed_zero_output(self):
        self.change('return n;')
        self.spec['control'] = dict(args=[0], expected=0)
        self.spec['probe'] = dict(args=[-0.0], expected=0)
        self.check('reproduced')

    def test_plain_script(self):
        self.change('if(n>1) n=1; return arguments[0]*2;')
        self.check('not_reproduced')

    def test_grok_plain_script(self):
        self.change('n=9; return arguments[0];')
        self.spec['control'] = dict(args=[9], expected=9)
        self.spec['probe'] = dict(args=[1], expected=9)
        self.check('not_reproduced')

    def test_explicit_strict(self):
        self.source('"use strict"; function charge(n){if(n>1)n=1;return arguments[0]*2}')
        self.spec['probe']['expected'] = 4
        self.check('not_reproduced')

    def test_commented_declaration(self):
        self.source('function /* fee */ charge /* units */ (n){return n*2}')
        self.check('reproduced')

    def test_comment_cannot_declare(self):
        self.source('// function charge(n)\nconst charge = n => n*2;')
        self.check('blocked')

    def test_confirmed_unchanged(self):
        self.assertEqual(self.check('reproduced')['evidence']['probe']['observed'], [4]*3)

    def test_false_alarm(self):
        self.change('return 2;')
        self.check('not_reproduced')

    def test_no_fix_command_even_with_approval_field(self):
        self.spec['approved'] = True
        self.check('blocked', 'fix')
        self.check('blocked')

    def test_missing_reviewer(self):
        self.spec['reviews'].pop()
        self.check('blocked')

    def test_same_family(self):
        self.spec['reviews'][0]['family'] = 'gpt'
        self.check('blocked')

    def test_missing_challenge(self):
        self.spec['reviews'][1]['decision'] = 'propose'
        self.check('blocked')

    def test_stale(self):
        self.src.write_text('changed')
        self.check('blocked')

    def test_bad_control(self):
        self.spec['control']['expected'] = 1
        self.assertIn('control failed', self.check('blocked')['reason'])

    def test_timeout(self):
        self.change('while(true){}')
        self.check('blocked')

    def test_no_host_bindings(self):
        self.change('return [typeof process,typeof fetch,typeof require,typeof std,typeof os].every(x=>x==="undefined")?2:5;')
        self.check('not_reproduced')

    def test_no_error_leak(self):
        self.change('throw Error("secret-test-marker");')
        self.check('blocked')

    def test_memory_cap(self):
        self.change('return new ArrayBuffer(64000000).byteLength;')
        self.check('blocked')

    def test_no_untrusted_strings(self):
        self.spec['probe']['args'] = ['secret-test-marker']
        self.check('blocked')


if __name__ == '__main__':
    unittest.main(verbosity=2)
