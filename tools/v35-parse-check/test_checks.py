"""Synthetic regression checks; no PDFs, student data or third-party dependencies."""
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import types
import unittest
from unittest.mock import patch

import run_checks
from validate import check


def document():
    student = dict(school='SYN', name='Synthetic Student', flags=[], grade='1', notes=[])
    run = dict(
        run='SYN.001', h_stops=2, h_riders=1, h_distance='100 m',
        h_start='7:00 AM', h_end='7:01 AM', issues=[],
        stops=[dict(seq=1, name='1 SYNTHETIC ROAD', load=1, students=[student],
                    time='7:00 AM', crossing=False),
               dict(seq=2, name='SYNTHETIC SCHOOL ACC', load=1, students=[],
                    time='7:01 AM', crossing=False)],
        steps=[dict(kind='move', action='Start', road='SYNTHETIC ROAD', dir='NE',
                    dist='0 m', dist_m=0, time='7:00 AM'),
               dict(kind='stop', seq=1, time='7:00 AM'),
               dict(kind='move', action='Continue', road='SYNTHETIC ROAD', dir='NE',
                    dist='100 m', dist_m=100, time=None),
               dict(kind='stop', seq=2, time='7:01 AM'),
               dict(kind='move', action='End', road='SYNTHETIC ROAD', dir=None,
                    dist='0 m', dist_m=0, time='7:01 AM')])
    return dict(runs=[run], warnings=[])


class CheckTests(unittest.TestCase):
    def test_orphan_note_blocks_otherwise_consistent_run_without_leaking_text(self):
        doc = document()
        self.assertTrue(check(doc)[0]['ok'])
        doc['runs'][0]['issues'].append('orphan note: SYNTHETIC_PRIVATE_NOTE')
        result = check(doc)[0]
        self.assertFalse(result['ok'])
        self.assertEqual(result['parser_issue_count'], 1)
        self.assertTrue(result['within_rounding_tolerance'])
        self.assertNotIn('SYNTHETIC_PRIVATE_NOTE', json.dumps(result))

    def test_header_times_may_differ_from_the_rows_by_up_to_5_minutes(self):
        doc = document()
        doc['runs'][0]['h_end'] = '7:06 AM'                # 5 minutes after the last row
        self.assertTrue(check(doc)[0]['ok'])
        doc['runs'][0]['h_end'] = '7:07 AM'                # 6 minutes
        self.assertEqual(check(doc)[0]['issues'], ['last time != header end'])

    def test_roundabout_actions_are_known(self):
        doc = document()
        steps = doc['runs'][0]['steps']
        steps[2:3] = [dict(steps[2], action='Enter Roundabout', dist='40 m', dist_m=40),
                      dict(steps[2], action='Second Exit', dist='60 m', dist_m=60)]
        self.assertEqual(check(doc)[0]['issues'], [])
        steps[3]['action'] = 'Second ExitKANATA'
        self.assertEqual(check(doc)[0]['issues'], ['step 4: unknown action'])

    def test_several_schools_together_carry_every_rider(self):
        doc = document()
        run = doc['runs'][0]
        student = run['stops'][0]['students'][0]
        run.update(h_riders=2, h_stops=3)
        run['stops'][0].update(load=2, students=[student, dict(student, name='Second Student')])
        run['stops'].append(dict(seq=3, name='SECOND SCHOOL ACC', load=1, students=[], time='7:01 AM', crossing=False))
        run['steps'].insert(4, dict(kind='stop', seq=3, time='7:01 AM'))  # same place: no move between
        self.assertEqual(check(doc)[0]['issues'], [])
        run['stops'][2]['load'] = 2
        self.assertEqual(check(doc)[0]['issues'], ['school stops load 3 != Riders 2'])

    def run_synthetic_report(self, doc):
        # Exercise the real CLI aggregation and real validator; substitute only
        # PDF extraction and the private report fixtures, not pass/fail logic.
        with tempfile.TemporaryDirectory() as temp:
            sample = Path(temp)/'synthetic.pdf'
            sample.write_bytes(b'Synthetic fixture; not a real PDF')
            samples = {'S1': hashlib.sha256(sample.read_bytes()).hexdigest(),
                       'S2': hashlib.sha256(sample.read_bytes()).hexdigest()}
            clean = check(document())[0]
            expected_values = tuple(clean[k] for k in (
                'stops', 'steps', 'student_rows', 'header_distance',
                'segment_sum_m', 'deviation_m', 'rounding_tolerance_m'))
            expected = {(sid, 'SYN.001'): expected_values for sid in samples}
            parser = types.ModuleType('parse_voyago')
            parser.parse = lambda path: copy.deepcopy(doc)
            output = io.StringIO()
            with patch.object(run_checks, 'SAMPLES', samples), \
                 patch.object(run_checks, 'EXPECTED', expected), \
                 patch.dict(sys.modules, {'pdfplumber': types.ModuleType('pdfplumber'),
                                          'parse_voyago': parser}), \
                 patch.object(sys, 'argv', ['run_checks.py', '--samples', temp]), \
                 contextlib.redirect_stdout(output):
                try:
                    run_checks.main()
                except SystemExit as exc:
                    return exc.code, output.getvalue()
            return 0, output.getvalue()

    def test_clean_report_succeeds(self):
        code, output = self.run_synthetic_report(document())
        self.assertEqual(code, 0)
        self.assertIn('2 个 Run 无未处理解析异常', output)

    def test_parser_issue_fails_cli_even_when_all_report_numbers_match(self):
        doc = document()
        doc['runs'][0]['issues'] = ['orphan note: SYNTHETIC_PRIVATE_NOTE']
        code, output = self.run_synthetic_report(doc)
        self.assertEqual(code, 1)
        self.assertIn('与报告一致', output)
        self.assertNotIn('个 Run 无未处理解析异常', output)
        self.assertNotIn('SYNTHETIC_PRIVATE_NOTE', output)

    def test_unhandled_document_line_fails_without_printing_source(self):
        doc = document()
        doc['warnings'] = ['unhandled pre-run line: SYNTHETIC_PRIVATE_TEXT']
        code, output = self.run_synthetic_report(doc)
        self.assertEqual(code, 1)
        self.assertNotIn('个 Run 无未处理解析异常', output)
        self.assertNotIn('SYNTHETIC_PRIVATE_TEXT', output)

    def test_missing_samples_remain_not_run(self):
        output = io.StringIO()
        with patch.dict(os.environ, {}, clear=True), \
             patch.object(sys, 'argv', ['run_checks.py']), \
             contextlib.redirect_stdout(output), \
             self.assertRaises(SystemExit) as exc:
            run_checks.main()
        self.assertEqual(exc.exception.code, 2)
        self.assertIn('NOT RUN', output.getvalue())
        self.assertNotIn('个 Run 无未处理解析异常', output.getvalue())


if __name__ == '__main__':
    unittest.main()
