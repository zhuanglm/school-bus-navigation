"""Generic parser engine + built-in Voyago config (docs/PARSER-PLUGINS.md, step 1).

The golden tests hold the engine to the development parser field for field, on
fictional PDFs only. Real route books are compared locally and never committed.
"""
import json
import os
import tempfile
import unittest
from io import BytesIO

from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen.canvas import Canvas
from sqlalchemy import insert

from backend import parser_engine as engine
from backend.db import new_id, utcnow, write_tx
from backend.db.schema import parser_configs
from backend.demo_pdf import demo_busplanner_pdf, demo_pdf
from backend.parser_worker import load, parse_preview
from storage_helpers import StorageCase

VOYAGO = (engine.BUILTIN_DIR / 'voyago-route-directions.yaml').read_text(encoding='utf-8')
BUSPLANNER = (engine.BUILTIN_DIR / 'busplanner-run-directions.yaml').read_text(encoding='utf-8')


def tricky_pdf():
    """Fictional Voyago-style layout with every row kind the config has to tell apart."""
    stream = BytesIO()
    c = Canvas(stream, pagesize=(612, 792), invariant=1)
    y = [760]

    def text(value, x=10, bold=False):
        c.setFont('Helvetica-Bold' if bold else 'Helvetica', 9)
        c.drawString(x, y[0], value)

    def nl():
        y[0] -= 15

    def row(time, action, desc, direction, distance, bold=False):
        for x, value in [(10, time), (85, action), (146, desc), (370, direction), (490, distance)]:
            if value:
                text(value, x=x, bold=bold)
        nl()

    for value in ['Route Directions', 'Route: V00', 'Driver: Operator: Voyago Capacity: 70 Vehicle: SYNTHETIC',
                  'Description: Fictional layout test', 'Schools: DEMO SCHOOL (SYN)', 'Stray header line',
                  'Run: SYN.002 Description: AM DEMO Frequency: MTWRF',
                  'Riders: 3 Stops: 3 Start Time: 7:00 AM End Time: 7:20 AM (20 min) Distance: 1.2 km',
                  'Schools: DEMO SCHOOL (SYN)', 'Time Action Description (Load)(Crossing) Dir Distance']:
        text(value)
        nl()
    row('7:00 AM', 'Start', 'EXAMPLE RD', 'NE', '0 m')
    text('SYNTHETIC NOTE BEFORE ANY STUDENT', 146)
    nl()
    row('7:02 AM', 'Stop 1', '1 EXAMPLE RD (NW) (2) (C)', '', '0.2 km', True)
    text('SYN:', 10); text('JK', 85); text('Example, Fictional*^', 146)
    nl()
    text('ALLERGY NOTE EFFECTIVE JAN 5TH', 146)
    nl()
    text('SYN:', 10); text('2', 85); text('Sample, Person', 146)
    nl()
    row('', 'Slight', 'SAMPLE AVE', 'E', '300 m')
    row('', 'Left', '', '', '')
    text('7:05 AM', 10); text('Sharp', 85)
    # Glued across the action/description boundary: 'Left' ends in the action column, 'CARP' starts after it.
    text('LeftCARP', 138.2 - stringWidth('Left', 'Helvetica', 9))
    text('N', 370); text('400 m', 490)
    nl()
    row('7:10 AM', 'Stop', '2 LONG FICTIONAL STOP NAME', '', '0.3 km', True)
    row('', '', 'CONTINUED (1)', '', '', True)
    text('SYN:', 10); text('SK', 85); text('Another, Example', 146)
    nl()
    row('7:20 AM', 'Stop 3', 'DEMO SCHOOL ACC (3)', '', '0.3 km', True)
    row('7:25 AM', '', '', '', '')
    row('7:20 AM', 'End', 'EXAMPLE RD', '', '0 m')
    text('* = Met at Bus, ^ = Bus Patroller')
    nl()
    text('Generated: 2026-12-04 7:00 AM 1 of 1')
    c.save()
    return stream.getvalue()


def wide_note_pdf():
    """Fictional stop with an effective date, and notes that start left of the description column."""
    stream = BytesIO()
    c = Canvas(stream, pagesize=(612, 792), invariant=1)
    y = [760]

    def text(value, x=10, bold=False):
        c.setFont('Helvetica-Bold' if bold else 'Helvetica', 9)
        c.drawString(x, y[0], value)

    def row(*cells, bold=False):
        for x, value in cells:
            text(value, x=x, bold=bold)
        y[0] -= 15

    for value in ['Route Directions', 'Route: V00', 'Run: SYN.003 Description: AM DEMO Frequency: MTWRF',
                  'Riders: 2 Stops: 2 Start Time: 7:00 AM End Time: 7:10 AM (10 min) Distance: 1 km',
                  'Time Action Description (Load)(Crossing) Dir Distance']:
        row((10, value))
    row((10, '7:00 AM'), (85, 'Start'), (146, 'EXAMPLE RD'), (370, 'S'), (490, '0m'))
    row((10, '7:01 AM'), (85, 'Stop 1'), (146, '1 EXAMPLE (2) Eff: 6/24/2024'), (490, '0m'), bold=True)
    for name in ['Example, One', 'Example, Two']:
        row((10, 'SYN:'), (85, '1'), (146, name))
        # The first word lands in the action column (x < 138), as in a real route book.
        row((134.6, 'REMOVE FROM V00, NEW STOPS ADDED ON V00/V01'))
    row((10, '7:01 AM'), (85, 'Continue'), (146, 'EXAMPLE RD'), (370, 'S'), (490, '900 m'))
    row((85, 'Right'), (146, 'SAMPLE CRES'), (370, 'W'), (490, '88.92 m'))
    row((10, '7:05 AM'), (85, 'Stop 2'), (146, '2 SAMPLE (2)'), (490, '0m'), bold=True)
    row((10, 'Generated: 2026-12-04 7:00 AM 1 of 1'))
    c.save()
    return stream.getvalue()


def two_school_pdf():
    """Fictional page-header layout: route and Run on one centred line; two schools at one place."""
    stream = BytesIO()
    c = Canvas(stream, pagesize=(612, 792), invariant=1)
    y = [760]

    def text(value, x=10, bold=False):
        c.setFont('Helvetica-Bold' if bold else 'Helvetica', 9)
        c.drawString(x, y[0], value)

    def row(*cells, bold=False):
        for x, value in cells:
            text(value, x=x, bold=bold)
        y[0] -= 15

    row((10, 'Route Directions'))
    row((200, 'Route: V07 Run: SYN.004'))
    row((10, 'Run: SYN.004'), (150, 'Description: V07 SAMPLE: 000-000-0000'), (420, 'Frequency: MTWRF'))
    row((10, 'Riders: 2 Stops: 3 Start Time: 2:39 PM'), (250, 'End Time: 2:50 PM (11 min)'), (420, 'Distance: 1 km'))
    row((10, 'Time Action Description (Load)(Crossing) Dir Distance'))
    row((10, '2:39 PM'), (85, 'Start'), (146, 'EXAMPLE RD'), (370, 'S'), (490, '0 m'))
    row((10, '2:40 PM'), (85, 'Stop 1'), (146, '1 EXAMPLE (2)'), (490, '0 m'), bold=True)
    for name in ['Example, One', 'Example, Two']:
        row((10, 'SYN:'), (85, '1'), (146, name))
    row((10, '2:40 PM'), (85, 'Continue'), (146, 'EXAMPLE RD'), (370, 'S'), (490, '1 km'))
    row((10, '2:50 PM'), (85, 'Stop 2'), (146, 'SAMPLE HIGH SCHOOL (1)'), (490, '0 m'), bold=True)
    row((10, '2:50 PM'), (85, 'Stop 3'), (146, 'SAMPLE INTERMEDIATE SCHOOL (1)'), (490, '0 m'), bold=True)
    row((10, '2:50 PM'), (85, 'End'), (146, 'EXAMPLE RD'), (490, '0 m'))
    row((10, 'Generated: 2026-12-04 7:00 AM 1 of 1'))
    c.save()
    return stream.getvalue()


def roundabout_pdf():
    """Fictional roundabout steps; the exit word is glued to the road name across the column line."""
    stream = BytesIO()
    c = Canvas(stream, pagesize=(612, 792), invariant=1)
    y = [760]

    def row(*cells, bold=False):
        for x, value in cells:
            c.setFont('Helvetica-Bold' if bold else 'Helvetica', 9)
            c.drawString(x, y[0], value)
        y[0] -= 15

    for value in ['Route Directions', 'Route: V00', 'Run: SYN.004 Description: AM DEMO Frequency: MTWRF',
                  'Riders: 0 Stops: 1 Start Time: 7:00 AM End Time: 7:05 AM (5 min) Distance: 1 km',
                  'Time Action Description (Load)(Crossing) Dir Distance']:
        row((10, value))
    row((10, '7:00 AM'), (85, 'Start'), (146, 'EXAMPLE RD'), (370, 'S'), (490, '0m'))
    row((85, 'Enter'), (146, 'EXAMPLE RD CIR'), (370, 'NW'), (490, '60 m'))
    row((85, 'Roundabout'))
    row((85, 'Second'), (126.1, 'ExitSAMPLE'), (190, 'AVE'), (370, 'SW'), (490, '700 m'))
    row((85, 'Third'), (113, 'Exit'), (146, 'OTHER DR'), (370, 'SE'), (490, '240 m'))
    row((10, '7:05 AM'), (85, 'Stop 1'), (146, 'DEMO SCHOOL ACC (0)'), (490, '0m'), bold=True)
    row((10, 'Generated: 2026-12-04 7:00 AM 1 of 1'))
    c.save()
    return stream.getvalue()


class Pdf:
    def __init__(self, data):
        self.data = data

    def __enter__(self):
        f = tempfile.NamedTemporaryFile(suffix='.pdf', delete=False)
        f.write(self.data)
        f.close()
        self.path = f.name
        return f.name

    def __exit__(self, *exc):
        os.unlink(self.path)


class GoldenTest(unittest.TestCase):
    def setUp(self):
        self.cfg = engine.load_config_text(VOYAGO)
        self.old = load('parse_voyago')

    def assertSameAsDevelopmentParser(self, data):
        with Pdf(data) as path:
            old = self.old.parse(path)
            new = engine.parse(path, self.cfg)
        self.assertEqual(json.dumps(new, ensure_ascii=False), json.dumps(old, ensure_ascii=False))
        return new

    def test_demo_pdf_is_identical(self):
        doc = self.assertSameAsDevelopmentParser(demo_pdf())
        self.assertEqual(len(doc['runs']), 2)

    def test_every_row_kind_is_identical(self):
        doc = self.assertSameAsDevelopmentParser(tricky_pdf())
        run = doc['runs'][0]
        stops = run['stops']
        self.assertEqual([s['seq'] for s in stops], [1, 2, 3])
        self.assertEqual(stops[0]['intersection_qualifier'], 'NW')
        self.assertTrue(stops[0]['crossing'])
        self.assertEqual(stops[0]['students'][0]['flags'], ['bus_patroller', 'met_at_bus'])
        self.assertEqual(stops[0]['students'][0]['note_types'], ['medical'])
        self.assertEqual(len(stops[0]['students'][0]['date_mentions']), 1)
        self.assertEqual(stops[1]['name'], 'LONG FICTIONAL STOP NAME CONTINUED')
        self.assertEqual(stops[2]['extra_times'], ['7:25 AM'])
        moves = [s for s in run['steps'] if s['kind'] == 'move']
        self.assertIn('Slight Left', [m['action'] for m in moves])
        sharp = next(m for m in moves if m['action'] == 'Sharp Left')
        self.assertEqual(sharp['road'], 'CARP')
        self.assertEqual(len(doc['warnings']), 1)
        self.assertTrue(any('orphan note' in i for i in run['issues']))


    def test_a_wide_note_under_a_dated_stop_is_a_note_not_a_move(self):
        doc = self.assertSameAsDevelopmentParser(wide_note_pdf())
        run = doc['runs'][0]
        stop = run['stops'][0]
        self.assertEqual((stop['name'], stop['load']), ('1 EXAMPLE', 2))
        self.assertIn('Eff: 6/24/2024', stop['raw'])
        self.assertEqual([st['notes'] for st in stop['students']],
                         [['REMOVE FROM V00, NEW STOPS ADDED ON V00/V01']] * 2)
        moves = [(m['action'], m['road']) for m in run['steps'] if m['kind'] == 'move']
        self.assertEqual(moves, [('Start', 'EXAMPLE RD'), ('Continue', 'EXAMPLE RD'), ('Right', 'SAMPLE CRES')])
        self.assertEqual(run['issues'], [])

    def test_a_roundabout_exit_glued_to_its_road_is_split_after_the_exit_word(self):
        doc = self.assertSameAsDevelopmentParser(roundabout_pdf())
        moves = [(m['action'], m['road']) for m in doc['runs'][0]['steps'] if m['kind'] == 'move']
        self.assertEqual(moves, [('Start', 'EXAMPLE RD'), ('Enter Roundabout', 'EXAMPLE RD CIR'),
                                 ('Second Exit', 'SAMPLE AVE'), ('Third Exit', 'OTHER DR')])

    def test_centred_route_line_and_two_schools_at_one_place(self):
        from backend.route_pipeline import same_place
        doc = self.assertSameAsDevelopmentParser(two_school_pdf())
        run = doc['runs'][0]
        self.assertEqual((doc['header']['route'], run['run'], run['h_riders'], run['h_stops']), ('V07', 'SYN.004', 2, 3))
        self.assertEqual(run['description'], 'V07 SAMPLE: 000-000-0000')
        self.assertEqual(same_place(run['steps']), {3: 2})
        self.assertEqual(run['issues'], [])
        with Pdf(two_school_pdf()) as path:
            preview = parse_preview(path)
        self.assertEqual(preview['runs'][0]['checks']['issues'], [])  # both school loads together = Riders

class BusPlannerTest(unittest.TestCase):
    def test_synthetic_browser_print_parses_and_passes_every_check(self):
        with Pdf(demo_busplanner_pdf()) as path:
            result = parse_preview(path)
        self.assertEqual(result['format']['format_id'], 'busplanner-run-directions')
        self.assertEqual(result['document_warning_count'], 0)
        run, = result['runs']
        self.assertEqual((run['status'], run['parser_issue_count'], run['checks']['ok']), ('needs_review', 0, True))
        self.assertEqual(run['comments'], ['FICTIONAL COMMENT'])
        self.assertEqual([(s['seq'], s['load'], len(s['students'])) for s in run['stops']], [(1, 2, 2), (2, 1, 1), (3, 3, 0)])
        self.assertEqual(run['stops'][0]['intersection_qualifier'], 'SE')
        self.assertEqual(run['stops'][2]['extra_times'], ['7:08 AM'])
        # The student list carried over the page break stays with stop 2; the repeated page header does not.
        self.assertEqual(run['stops'][1]['students'][0]['grade'], 'JK')
        self.assertEqual([s['action'] for s in run['steps'] if s['kind'] == 'move'],
                         ['Start', 'Continue', 'Sharp Right', 'Left', 'End'])

    def test_each_format_only_recognises_its_own_files(self):
        cfgs = engine.builtin_configs()
        for data, expected in ((demo_pdf(), 'voyago-route-directions'), (demo_busplanner_pdf(), 'busplanner-run-directions')):
            with Pdf(data) as path:
                self.assertEqual(parse_preview(path, configs=cfgs)['format']['format_id'], expected)

    def test_trace_masks_student_lines(self):
        cfg = engine.load_config_text(BUSPLANNER)
        trace = []
        with Pdf(demo_busplanner_pdf()) as path:
            engine.parse(path, cfg, trace)
        text = json.dumps(trace)
        for name in ('Example, Fictional', 'Sample, Person', 'Another, Example'):
            self.assertNotIn(name, text)
        self.assertIn('XXX: XX Xxxxxxx, Xxxxxxxxx*', text)
        kinds = {t['kind'] for t in trace}
        self.assertTrue({'student', 'stop', 'move', 'dropped', 'extra_time', 'line:start_run'} <= kinds)
        self.assertNotIn('synthetic', text)   # the footer's file path is masked too
        self.assertNotIn('FICTIONAL COMMENT', text)   # Run comments may name a student
        self.assertIn('line:run_note', kinds)

    def test_browser_copy_has_comment_count_not_text(self):
        from backend.student_view import redact_result
        with Pdf(demo_busplanner_pdf()) as path:
            result = redact_result(parse_preview(path))
        self.assertNotIn('FICTIONAL COMMENT', json.dumps(result))
        self.assertEqual(result['runs'][0]['comment_count'], 1)


class ConfigCheckTest(unittest.TestCase):
    def refuse(self, text, message):
        with self.assertRaises(engine.ConfigError) as ctx:
            engine.load_config_text(text)
        self.assertIn(message, str(ctx.exception))

    def test_unknown_or_unsafe_content_is_refused(self):
        self.refuse(VOYAGO + '\nexec: rm\n', 'unknown keys')
        self.refuse(VOYAGO.replace('kind: move', 'kind: run_code'), 'unknown kind')
        self.refuse(VOYAGO.replace('checks: [route_totals]', 'checks: [call_home]'), 'checks')
        self.refuse(VOYAGO.replace("first_word: '^[A-Z]{2,4}:$'", "first_word: '([A-Z'"), 'bad pattern')
        self.refuse(VOYAGO.replace("first_word: '^[A-Z]{2,4}:$'", "first_word: '" + 'A' * 500 + "'"), 'longer')
        self.refuse(VOYAGO.replace('filled: [action], empty', 'filled: [salary], empty'), 'unknown column')
        self.refuse(VOYAGO.replace('schema: 1', 'schema: 2'), 'not supported')
        self.refuse('!!python/object/apply:os.system ["true"]', 'not valid YAML')
        self.refuse('- just a list', 'must be a mapping')
        self.refuse('a: ' + 'x' * 70000, 'too large')

    def test_builtin_loads_with_hash(self):
        cfgs = engine.builtin_configs()
        self.assertEqual([c['format_id'] for c in cfgs], ['busplanner-run-directions', 'voyago-route-directions'])
        self.assertTrue(all(len(c['_sha256']) == 64 for c in cfgs))

    def test_patterns_run_under_re2(self):
        # Look-around and back-references are not RE2: refused instead of risking a stalled server.
        self.refuse(VOYAGO.replace("first_word: '^[A-Z]{2,4}:$'", "first_word: '^(?=[A-Z])\\w+:$'"), 'RE2')
        self.refuse(VOYAGO.replace("first_word: '^[A-Z]{2,4}:$'", "first_word: '^(a)\\1$'"), 'RE2')

    def test_append_to_only_on_run_lines(self):
        self.refuse(BUSPLANNER.replace("run: present, do: run, append_to: comments", "do: header, append_to: comments"),
                    'append_to')


class WorkerTest(unittest.TestCase):
    def test_preview_records_config_and_refuses_unknown_or_conflicting_formats(self):
        cfg = engine.load_config_text(VOYAGO)
        with Pdf(demo_pdf()) as path:
            result = parse_preview(path, configs=[cfg])
            self.assertEqual(result['format']['format_id'], 'voyago-route-directions')
            self.assertEqual(result['format']['config_sha256'], cfg['_sha256'])
            self.assertEqual(len(result['runs']), 2)
            other = engine.load_config_text(VOYAGO.replace('format_id: voyago-route-directions',
                                                           'format_id: other-format'))
            self.assertEqual(parse_preview(path, configs=[cfg, other])['error'], 'format_conflict')
            self.assertEqual(parse_preview(path, configs=[])['error'], 'unsupported_format')


class EnabledConfigTest(StorageCase, unittest.TestCase):
    def setUp(self):
        self.make_db()

    def tearDown(self):
        self.drop_db()

    def add(self, version, body, state='ENABLED', format_id='voyago-route-directions'):
        now = utcnow()
        with write_tx(self.engine) as conn:
            conn.execute(insert(parser_configs).values(
                id=new_id(), format_id=format_id, version=version, yaml_text=body, sha256='x', state=state,
                created_by=self.user, created_at=now,
                enabled_by=self.user if state == 'ENABLED' else None, enabled_at=now if state == 'ENABLED' else None))

    def test_enabled_row_replaces_builtin_and_bad_rows_are_ignored(self):
        def voyago():
            return next(c for c in engine.enabled_configs(self.url) if c['format_id'] == 'voyago-route-directions')
        self.assertEqual(voyago()['_source'], 'builtin')
        self.add(1, VOYAGO, state='DRAFT')
        self.assertEqual(voyago()['_source'], 'builtin')
        self.add(2, VOYAGO.replace('title: Voyago Route Directions', 'title: Voyago v2'))
        self.assertEqual((voyago()['_source'], voyago()['_version'], voyago()['title']), ('table', 2, 'Voyago v2'))
        self.add(1, 'not: [valid', format_id='broken-format')
        self.assertEqual(len(engine.enabled_configs(self.url)), 2)

    def test_one_enabled_version_per_format(self):
        self.add(1, VOYAGO)
        with self.assertRaises(Exception):
            self.add(2, VOYAGO)

    def test_missing_table_falls_back_to_builtins(self):
        path = tempfile.mktemp(suffix='.db')
        try:
            self.assertEqual({c['_source'] for c in engine.enabled_configs(f'sqlite:///{path}')}, {'builtin'})
        finally:
            if os.path.exists(path):
                os.unlink(path)


if __name__ == '__main__':
    unittest.main()


class CrossFormatTest(unittest.TestCase):
    """The same Run printed by Voyago and by BusPlanner must not read as a different route."""

    def test_distances_agree_within_each_formats_rounding(self):
        from backend.run_diff import _same_distance, same_leg
        self.assertTrue(_same_distance('388.72 m', '0.39 km'))
        self.assertTrue(_same_distance('1.16 km', '1.16 km'))
        self.assertTrue(_same_distance('46.78 m', '0.05 km'))
        self.assertTrue(_same_distance('0 m', '0 km'))
        self.assertFalse(_same_distance('388.72 m', '0.41 km'))
        self.assertFalse(_same_distance('229.1 m', '142.63 m'))
        leg = lambda d: [dict(action='LEFT', road='EXAMPLE RD', dir='SW', dist=d)]  # noqa: E731
        self.assertTrue(same_leg(leg('229.1 m'), leg('0.23 km')))
        self.assertFalse(same_leg(leg('229.1 m'), leg('0.23 km') + leg('0.10 km')))
        self.assertFalse(same_leg(leg('229.1 m'), [dict(leg('0.23 km')[0], dir='NE')]))

    def test_run_school_gets_the_code_the_header_prints(self):
        doc = dict(header=dict(schools='ST. EXAMPLE SCHOOL (SCH) , OTHER SCHOOL (OTH)'),
                   runs=[dict(schools='ST. EXAMPLE SCHOOL'), dict(schools='UNKNOWN SCHOOL'),
                         dict(schools='OTHER SCHOOL (OTH)')])
        engine.fill_school_codes(doc)
        self.assertEqual([r['schools'] for r in doc['runs']],
                         ['ST. EXAMPLE SCHOOL (SCH)', 'UNKNOWN SCHOOL', 'OTHER SCHOOL (OTH)'])
        with Pdf(demo_busplanner_pdf()) as path:
            self.assertEqual(parse_preview(path)['runs'][0]['schools'], 'DEMO SCHOOL (SYN)')


class StopChangeLabelTest(unittest.TestCase):
    def side(self, met, total=7, time='8:44 AM'):
        from backend.student_view import summary
        return dict(time=time, students=summary([('JK', i < met) for i in range(total)]), people=None, before=[])

    def test_same_riders_different_met_at_bus_is_labelled_as_such(self):
        from backend.run_diff import stop_changes
        self.assertEqual(stop_changes(self.side(0), self.side(2)), ['met_at_bus'])
        self.assertEqual(stop_changes(self.side(0), self.side(0, total=8)), ['students'])
        self.assertEqual(stop_changes(self.side(1), self.side(1)), [])


@unittest.skipUnless(__import__('shutil').which('node'), 'node is required to read the page words')
class DiffWordsTest(unittest.TestCase):
    def test_every_difference_label_has_text_in_every_language(self):
        import subprocess
        from pathlib import Path
        from backend.run_diff import CHANGE_LABELS, HEADER_FIELDS
        app = Path(__file__).resolve().parents[1] / 'backend/web/app.js'
        script = ("const s=require('fs').readFileSync(process.argv[1],'utf8');const i=s.indexOf('const diffWords=');"
                  "const j=s.indexOf('};',i)+2;const d=new Function(s.slice(i,j)+';return diffWords;')();"
                  "console.log(JSON.stringify(d,(k,v)=>typeof v==='function'?'fn':v));")
        words = json.loads(subprocess.run(['node', '-e', script, str(app)], capture_output=True, text=True,
                                          check=True).stdout)
        for lang in ('zh', 'en', 'fr'):
            self.assertEqual(set(CHANGE_LABELS) - set(words[lang]['change']), set(), lang)
            self.assertEqual(set(HEADER_FIELDS) - set(words[lang]['fields']), set(), lang)
            self.assertIn('hidden', words[lang])
