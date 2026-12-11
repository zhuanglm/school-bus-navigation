"""Generic route-book parser driven by declarative format configs (docs/PARSER-PLUGINS.md).

A config only chooses and tunes the processing steps defined here; it cannot add
code. Everything in a config is checked against fixed lists before use, so an
unknown key, rule kind or check is refused rather than ignored.

Step 1 ships built-in configs from backend/parser_configs. Rows in the
parser_configs table with state ENABLED replace a built-in of the same
format_id. Importing outside configs (and running their patterns under RE2)
comes with the format lab in step 2.
"""
from collections import OrderedDict
import hashlib
from pathlib import Path
import re

import re2
import yaml

ENGINE_VERSION = '1.0.0'
CONFIG_SCHEMA = 1
BUILTIN_DIR = Path(__file__).resolve().parent / 'parser_configs'

COLUMNS = ('time', 'action', 'desc', 'dir', 'dist')
LINE_DO = ('skip', 'header', 'generated', 'legend', 'start_run', 'run')
ROW_KINDS = ('student', 'note', 'continue_action', 'extra_time', 'continue_stop', 'stop', 'move', 'skip')
LAST_ROW = {'student': 'student', 'note': 'note', 'stop': 'stop', 'move': 'move'}
WHEN_KEYS = ('first_x0_lt', 'first_x0_in', 'first_word', 'regex', 'bold', 'filled', 'empty',
             'any_filled', 'col_startswith', 'after')
CHECKS = ('route_totals',)
TYPES = {'int': int, 'float': float}
MAX_PATTERN = 400
MAX_RULES = 60
MAX_CONFIG_BYTES = 64 * 1024


class ConfigError(ValueError):
    pass


# ---------------------------------------------------------------- config checks

def _need(cond, msg):
    if not cond:
        raise ConfigError(msg)


def _keys(d, allowed, where, required=()):
    _need(isinstance(d, dict), f'{where}: must be a mapping')
    extra = set(d) - set(allowed)
    _need(not extra, f'{where}: unknown keys {sorted(extra)}')
    missing = [k for k in required if k not in d]
    _need(not missing, f'{where}: missing {missing}')


def _pattern(p, where):
    _need(isinstance(p, str) and p, f'{where}: pattern must be text')
    _need(len(p) <= MAX_PATTERN, f'{where}: pattern longer than {MAX_PATTERN}')
    return _re2(p, where)


def _re2(p, where):
    # RE2 runs in linear time, so a badly written pattern cannot stall the server.
    try:
        return re2.compile(p)
    except Exception:
        raise ConfigError(f'{where}: bad pattern (RE2 syntax, no look-around or back-references)') from None


def _strings(v, where):
    _need(isinstance(v, list) and all(isinstance(x, str) and x for x in v), f'{where}: must be a list of text')
    return v


def _cols(v, where):
    _strings(v, where)
    _need(all(c in COLUMNS for c in v), f'{where}: unknown column')
    return v


def _check_line(rule, i):
    where = f'lines[{i}]'
    _keys(rule, ('regex', 'startswith', 'contains', 'run', 'do', 'search', 'rest_as', 'types', 'append_to'), where, ('do',))
    _need(rule['do'] in LINE_DO, f'{where}: unknown do {rule["do"]!r}')
    _need(sum(k in rule for k in ('regex', 'startswith', 'contains')) == 1,
          f'{where}: exactly one of regex, startswith, contains')
    if 'regex' in rule:
        rule['_re'] = _pattern(rule['regex'], where)
    for k in ('startswith', 'contains'):
        if k in rule:
            _need(isinstance(rule[k], str) and rule[k], f'{where}: {k} must be text')
    if 'run' in rule:
        _need(rule['run'] in ('absent', 'present'), f'{where}: run must be absent or present')
    if 'search' in rule:
        _need(isinstance(rule['search'], dict) and rule['search'], f'{where}: search must be a mapping')
        rule['_search'] = {k: _pattern(p, f'{where}.search.{k}') for k, p in rule['search'].items()}
    if 'rest_as' in rule:
        _need('startswith' in rule and isinstance(rule['rest_as'], str), f'{where}: rest_as needs startswith')
    if 'types' in rule:
        _need(isinstance(rule['types'], dict) and all(t in TYPES for t in rule['types'].values()),
              f'{where}: types must map to int or float')
    if 'append_to' in rule:
        _need(rule['do'] == 'run' and rule.get('run') == 'present' and isinstance(rule['append_to'], str)
              and re.fullmatch(r'[a-z_]{1,32}', rule['append_to']), f'{where}: append_to needs do run, run present')
    if rule['do'] == 'start_run':
        _need('_re' in rule and 'run' in rule['_re'].groupindex, f'{where}: start_run needs a regex with group run')
    if rule['do'] == 'generated':
        _need('_re' in rule and 'generated' in rule['_re'].groupindex,
              f'{where}: generated needs a regex with group generated')
    if rule['do'] in ('header', 'run'):
        _need('_re' in rule or '_search' in rule or 'rest_as' in rule, f'{where}: nothing to capture')


def _check_when(when, where):
    _keys(when, WHEN_KEYS, where)
    for k in ('filled', 'empty', 'any_filled'):
        if k in when:
            _cols(when[k], f'{where}.{k}')
    if 'first_word' in when:
        when['_first_word'] = _pattern(when['first_word'], f'{where}.first_word')
    if 'regex' in when:
        when['_regex'] = _pattern(when['regex'], f'{where}.regex')
    if 'first_x0_lt' in when:
        _need(isinstance(when['first_x0_lt'], (int, float)), f'{where}.first_x0_lt: number')
    if 'first_x0_in' in when:
        v = when['first_x0_in']
        _need(isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v),
              f'{where}.first_x0_in: [from, to]')
    if 'bold' in when:
        _need(isinstance(when['bold'], bool), f'{where}.bold: true or false')
    if 'col_startswith' in when:
        v = when['col_startswith']
        _need(isinstance(v, dict) and all(c in COLUMNS and isinstance(p, str) for c, p in v.items()),
              f'{where}.col_startswith: column to text')
    if 'after' in when:
        _strings(when['after'], f'{where}.after')
        _need(all(a in LAST_ROW.values() for a in when['after']), f'{where}.after: unknown row kind')


def _check_row(rule, i):
    where = f'rows[{i}]'
    _keys(rule, ('kind', 'when', 'orphan_issue', 'school_word', 'grade_word', 'name_from_word',
                 'strip_suffix', 'trailing_flags', 'number', 'number_fallback'), where, ('kind', 'when'))
    _need(rule['kind'] in ROW_KINDS, f'{where}: unknown kind {rule["kind"]!r}')
    _check_when(rule['when'], f'{where}.when')
    if rule['kind'] == 'student':
        for k in ('school_word', 'grade_word', 'name_from_word'):
            _need(isinstance(rule.get(k), int) and rule[k] >= 0, f'{where}: {k} must be a word index')
        flags = rule.get('trailing_flags', {})
        _need(isinstance(flags, dict) and all(isinstance(k, str) and len(k) == 1 for k in flags),
              f'{where}: trailing_flags maps one character to a flag')
    if rule['kind'] == 'stop':
        _keys(rule.get('number', {}), ('col', 'regex'), f'{where}.number', ('col', 'regex'))
        rule['number']['_re'] = _pattern(rule['number']['regex'], f'{where}.number.regex')
        _need(rule['number']['col'] in COLUMNS and 'seq' in rule['number']['_re'].groupindex,
              f'{where}.number: needs a column and a group seq')
        if 'number_fallback' in rule:
            fb = rule['number_fallback']
            _keys(fb, ('when_col', 'when_regex', 'col', 'regex'), f'{where}.number_fallback',
                  ('when_col', 'when_regex', 'col', 'regex'))
            fb['_when'] = _pattern(fb['when_regex'], f'{where}.number_fallback.when_regex')
            fb['_re'] = _pattern(fb['regex'], f'{where}.number_fallback.regex')
            _need(fb['when_col'] in COLUMNS and fb['col'] in COLUMNS and {'seq', 'rest'} <= set(fb['_re'].groupindex),
                  f'{where}.number_fallback: needs columns and groups seq, rest')


def check_config(cfg):
    """Validate a config in place (compiling its patterns) and return it."""
    _keys(cfg, ('format_id', 'title', 'schema', 'detect', 'page', 'lines', 'before_first_run', 'rows',
                'stop_name', 'distance', 'notes', 'checks'), 'config',
          ('format_id', 'schema', 'detect', 'page', 'lines', 'rows', 'stop_name', 'distance', 'checks'))
    _need(cfg['schema'] == CONFIG_SCHEMA, f'config: schema {cfg["schema"]!r} not supported')
    _need(isinstance(cfg['format_id'], str) and re.fullmatch(r'[a-z0-9][a-z0-9-]{2,63}', cfg['format_id']),
          'config: format_id must be lower-case letters, digits and dashes')
    _keys(cfg['detect'], ('page1_contains', 'refines'), 'detect', ('page1_contains',))
    _strings(cfg['detect']['page1_contains'], 'detect.page1_contains')
    _need(isinstance(cfg['detect'].get('refines', ''), str), 'detect.refines: a format_id')
    page = cfg['page']
    _keys(page, ('line_tolerance_pt', 'bold_font_contains', 'columns', 'split_glued', 'drop_lines', 'edge_pt'), 'page',
          ('line_tolerance_pt', 'bold_font_contains', 'columns'))
    cols = page['columns']
    _need(isinstance(cols, dict) and set(cols) == set(COLUMNS), f'page.columns: exactly {list(COLUMNS)}')
    for k, v in cols.items():
        _need(isinstance(v, list) and len(v) == 2 and all(isinstance(x, (int, float)) for x in v) and v[0] < v[1],
              f'page.columns.{k}: [from, to]')
    if 'split_glued' in page:
        _keys(page['split_glued'], ('boundary', 'prefixes'), 'page.split_glued', ('boundary', 'prefixes'))
        _need(page['split_glued']['boundary'] in COLUMNS, 'page.split_glued.boundary: unknown column')
        _strings(page['split_glued']['prefixes'], 'page.split_glued.prefixes')
    _need(isinstance(page.get('edge_pt', 40), (int, float)), 'page.edge_pt: number')
    drops = page.get('drop_lines', [])
    _need(isinstance(drops, list) and len(drops) <= MAX_RULES, 'page.drop_lines: list')
    for i, d in enumerate(drops):
        _keys(d, ('regex', 'zone'), f'page.drop_lines[{i}]', ('regex',))
        _need(d.get('zone', 'any') in ('top', 'bottom', 'any'), f'page.drop_lines[{i}].zone: top, bottom or any')
        d['_re'] = _pattern(d['regex'], f'page.drop_lines[{i}].regex')
    _need(isinstance(cfg['lines'], list) and len(cfg['lines']) <= MAX_RULES, 'lines: list too long')
    for i, rule in enumerate(cfg['lines']):
        _check_line(rule, i)
    _need(cfg.get('before_first_run', 'warn') in ('warn', 'skip'), 'before_first_run: warn or skip')
    _need(isinstance(cfg['rows'], list) and 0 < len(cfg['rows']) <= MAX_RULES, 'rows: 1 to 60 rules')
    for i, rule in enumerate(cfg['rows']):
        _check_row(rule, i)
    sn = cfg['stop_name']
    _keys(sn, ('load_regex', 'qualifier_regex'), 'stop_name', ('load_regex', 'qualifier_regex'))
    sn['_load'] = _pattern(sn['load_regex'], 'stop_name.load_regex')
    _need('load' in sn['_load'].groupindex, 'stop_name.load_regex: needs group load')
    sn['_qualifier'] = _pattern(sn['qualifier_regex'], 'stop_name.qualifier_regex')
    dist = cfg['distance']
    _keys(dist, ('regex', 'units'), 'distance', ('regex', 'units'))
    dist['_re'] = _pattern(dist['regex'], 'distance.regex')
    _need({'value', 'unit'} <= set(dist['_re'].groupindex), 'distance.regex: needs groups value, unit')
    _need(isinstance(dist['units'], dict) and all(isinstance(v, (int, float)) for v in dist['units'].values()),
          'distance.units: unit to metres')
    notes = cfg.get('notes', {})
    _keys(notes, ('kinds', 'default_kind', 'date_regex'), 'notes')
    if notes:
        _need(isinstance(notes.get('kinds', {}), dict), 'notes.kinds: kind to pattern')
        # Note keywords are matched ignoring case.
        notes['_kinds'] = [(k, _pattern(p, f'notes.kinds.{k}') and _re2('(?i)' + p, f'notes.kinds.{k}'))
                           for k, p in notes.get('kinds', {}).items()]
        if 'date_regex' in notes:
            _pattern(notes['date_regex'], 'notes.date_regex')
            notes['_date'] = _re2('(?i)' + notes['date_regex'], 'notes.date_regex')
    _strings(cfg['checks'], 'checks')
    _need(all(c in CHECKS for c in cfg['checks']), f'checks: only {list(CHECKS)}')
    return cfg


def load_config_text(text):
    _need(isinstance(text, str) and len(text.encode()) <= MAX_CONFIG_BYTES, 'config: too large')
    try:
        cfg = yaml.safe_load(text)
    except yaml.YAMLError:
        raise ConfigError('config: not valid YAML') from None
    cfg = check_config(cfg)
    cfg['_sha256'] = hashlib.sha256(text.encode()).hexdigest()
    return cfg


def builtin_configs():
    return [dict(load_config_text(p.read_text(encoding='utf-8')), _source='builtin', _version=0)
            for p in sorted(BUILTIN_DIR.glob('*.yaml'))]


def enabled_configs(database_url=None):
    """Built-in configs, replaced per format_id by the ENABLED row of parser_configs."""
    configs = {c['format_id']: c for c in builtin_configs()}
    if database_url:
        from sqlalchemy import create_engine, text
        from sqlalchemy.exc import SQLAlchemyError
        try:
            engine = create_engine(database_url)
            with engine.connect() as conn:
                rows = conn.execute(text("select format_id, version, yaml_text from parser_configs "
                                         "where state = 'ENABLED'")).all()
            engine.dispose()
        except SQLAlchemyError:
            rows = []          # table not migrated yet: built-ins only
        for fid, version, body in rows:
            try:
                cfg = load_config_text(body)
            except ConfigError:
                continue       # never let a stored row break uploads; it was checked when enabled
            if cfg['format_id'] == fid:
                configs[fid] = dict(cfg, _source='table', _version=version)
    return list(configs.values())


# ---------------------------------------------------------------- page model

def detect(configs, first_page_text):
    """Configs whose detection matches page 1.

    A config may declare detect.refines: <format_id> for a layout variant of that format (e.g. the Voyago
    layout with a "From Start" column). When both match and the variant's page1_contains includes all of
    the other's, the variant alone is returned. Any other double match stays a conflict for the caller.
    """
    hits = [c for c in configs if all(s in first_page_text for s in c['detect']['page1_contains'])]
    refined = {c['detect']['refines'] for c in hits if c['detect'].get('refines')}
    return [c for c in hits if not (c['format_id'] in refined and any(
        h['detect'].get('refines') == c['format_id']
        and set(c['detect']['page1_contains']) < set(h['detect']['page1_contains']) for h in hits))]


def lines_of(page, cfg, dropped=None):
    pg = cfg['page']
    glued = pg.get('split_glued')
    words = []
    for w in page.extract_words(extra_attrs=['fontname']):
        if glued:
            b = pg['columns'][glued['boundary']][1]
            if w['x0'] < b < w['x1'] and w['text'].startswith(tuple(glued['prefixes'])):
                # Only split action-like words, not header text crossing this x.
                ch = [c for c in page.chars if abs(c['top'] - w['top']) < 2 and w['x0'] - 0.5 <= c['x0'] < w['x1']]
                ch.sort(key=lambda c: c['x0'])
                left = [c for c in ch if c['x0'] < b]
                right = [c for c in ch if c['x0'] >= b]
                if left and right:
                    for part in (left, right):
                        words.append(dict(w, text=''.join(c['text'] for c in part), x0=part[0]['x0'],
                                          x1=part[-1]['x1'], split_boundary=True))
                    continue
        words.append(w)
    tol = pg['line_tolerance_pt']
    rows = OrderedDict()
    for w in sorted(words, key=lambda w: (round(w['top']), w['x0'])):
        key = None
        for k in rows:
            if abs(k - w['top']) < tol:
                key = k
                break
        if key is None:
            key = w['top']
            rows[key] = []
        rows[key].append(w)
    bold = pg['bold_font_contains']
    edge = pg.get('edge_pt', 40)
    out = []
    for top, ws in rows.items():
        ws.sort(key=lambda w: w['x0'])
        line = dict(top=top, words=ws, text=' '.join(w['text'] for w in ws),
                    bold=all(bold in w['fontname'] for w in ws), x0=ws[0]['x0'])
        if _dropped(pg.get('drop_lines', ()), line, edge, page.height):
            if dropped is not None:
                dropped.append(line)
            continue
        out.append(line)
    return out


def _dropped(drops, line, edge, height):
    """Page furniture such as a browser's print header and footer."""
    for d in drops:
        zone = d.get('zone', 'any')
        if zone == 'top' and line['top'] > edge:
            continue
        if zone == 'bottom' and line['top'] < height - edge:
            continue
        if d['_re'].search(line['text']):
            return True
    return False


def cols(ws, cfg):
    c = {k: [] for k in COLUMNS}
    for w in ws:
        for k, (a, b) in cfg['page']['columns'].items():
            if a <= w['x0'] < b:
                c[k].append(w['text'])
                break
    return {k: ' '.join(' '.join(v).split()) for k, v in c.items()}


def dist_m(s, cfg):
    d = cfg['distance']
    m = d['_re'].match(s.strip())
    if not m:
        return None
    try:
        v = float(m.group('value'))
    except ValueError:
        return None
    return v * d['units'][m.group('unit')] if m.group('unit') in d['units'] else None


# ---------------------------------------------------------------- parsing

def _line_matches(rule, t, run):
    if rule.get('run') == 'absent' and run is not None:
        return None
    if rule.get('run') == 'present' and run is None:
        return None
    if 'startswith' in rule:
        return {} if t.startswith(rule['startswith']) else None
    if 'contains' in rule:
        return {} if rule['contains'] in t else None
    m = rule['_re'].match(t)
    return _groups(rule['_re'], m) if m else None


def _groups(pattern, m):
    # In pattern order (RE2's groupdict order is not), so output key order is stable.
    return {k: m.group(k) for k, _ in sorted(pattern.groupindex.items(), key=lambda kv: kv[1])}


def _captures(rule, t, groups, strip):
    vals = dict(groups)
    if 'rest_as' in rule:
        vals[rule['rest_as']] = t[len(rule['startswith']):].strip()
    for k, p in rule.get('_search', {}).items():
        m = p.search(t)
        vals[k] = m.group(1) if m else None
    for k, typ in rule.get('types', {}).items():
        if vals.get(k) is not None:
            vals[k] = TYPES[typ](vals[k])
    if strip:
        vals = {k: v.strip() if isinstance(v, str) else v for k, v in vals.items()}
    return vals


def _when(w, ln, c):
    ws = ln['words']
    if 'first_x0_lt' in w and not ws[0]['x0'] < w['first_x0_lt']:
        return False
    if 'first_x0_in' in w and not w['first_x0_in'][0] <= ws[0]['x0'] < w['first_x0_in'][1]:
        return False
    if '_first_word' in w and not w['_first_word'].match(ws[0]['text']):
        return False
    if '_regex' in w and not w['_regex'].match(ln['text']):
        return False
    if 'bold' in w and ln['bold'] != w['bold']:
        return False
    if any(not c[k] for k in w.get('filled', ())):
        return False
    if any(c[k] for k in w.get('empty', ())):
        return False
    if 'any_filled' in w and not any(c[k] for k in w['any_filled']):
        return False
    if any(not c[k].startswith(p) for k, p in w.get('col_startswith', {}).items()):
        return False
    return True


# Trace kinds whose text may hold a student's name or note, or something unrecognised:
# the trace shows their shape only (letters masked), never the text.
MASKED = {'student', 'note', 'orphan', 'unclassified', 'pre_run', 'dropped', 'line:run_note'}
MAX_TRACE = 3000


def mask(text):
    return re.sub(r'[a-z]', 'x', re.sub(r'[A-Z]', 'X', text))


def parse(path, cfg, trace=None):
    """Parse one PDF with one config. Output matches the development parser's structure.

    trace, when a list, receives how each line was classified (for the format lab).
    """
    import pdfplumber
    doc = dict(file=str(path).split('/')[-1], header={}, runs=[], legend=None, generated=set(), warnings=[])
    st = dict(run=None, last_row=None, last_student=None)

    def note(pn, ln, kind):
        if trace is not None and len(trace) < MAX_TRACE:
            text = ln['text']
            trace.append(dict(page=pn, top=round(ln['top'], 1), kind=kind, bold=ln['bold'],
                              text=mask(text) if kind in MASKED else text))

    with pdfplumber.open(path) as pdf:
        for pn, page in enumerate(pdf.pages, 1):
            dropped = [] if trace is not None else None
            for ln in lines_of(page, cfg, dropped):
                note(pn, ln, _parse_line(doc, st, cfg, pn, ln))
            for ln in dropped or ():
                note(pn, ln, 'dropped')
    _finish(doc, cfg)
    fill_school_codes(doc)
    doc['generated'] = sorted(doc['generated'])
    return doc


_SCHOOL = re.compile(r'^(.*?)\s*\(([A-Z0-9]{2,6})\)$')


def fill_school_codes(doc):
    """Add the school code to a Run's school when only the file header prints it.

    BusPlanner's Run line says 'ST. EXAMPLE SCHOOL' while its header says 'ST. EXAMPLE SCHOOL (SCH)';
    Voyago prints the code in both. Without this the same Run reads as a different school, and the
    saved version is linked to no school. Only exact name matches are filled; anything else is left as printed.
    """
    codes = {}
    for part in (doc['header'].get('schools') or '').split(','):
        m = _SCHOOL.match(part.strip())
        if m:
            codes.setdefault(' '.join(m.group(1).upper().split()), set()).add(m.group(2))
    for run in doc['runs']:
        names = [p.strip() for p in (run.get('schools') or '').split(',')]
        if not run.get('schools') or any(_SCHOOL.match(n) for n in names):
            continue
        filled = []
        for name in names:
            found = codes.get(' '.join(name.upper().split()), set())
            if len(found) != 1:
                break
            filled.append(f'{name} ({next(iter(found))})')
        else:
            run['schools'] = ', '.join(filled)


def _parse_line(doc, st, cfg, pn, ln):
    t = ln['text']
    run = st['run']
    for rule in cfg['lines']:
        groups = _line_matches(rule, t, run)
        if groups is None:
            continue
        do = rule['do']
        if do == 'header':
            doc['header'].update(_captures(rule, t, groups, strip=True))
        elif do == 'generated':
            doc['generated'].add(groups['generated'])
        elif do == 'legend':
            doc['legend'] = t
        elif do == 'start_run':
            run = dict(_captures(rule, t, groups, strip=False), page_start=pn, steps=[], stops=[], issues=[])
            doc['runs'].append(run)
            st.update(run=run, last_row=None, last_student=None)
        elif do == 'run' and 'append_to' in rule:
            vals = _captures(rule, t, groups, strip=True)
            run.setdefault(rule['append_to'], []).append(' '.join(str(v) for v in vals.values() if v is not None))
            return 'line:run_note'   # free text that may name a student: masked in the trace
        elif do == 'run':
            run.update(_captures(rule, t, groups, strip=False))
        return 'line:' + do
    if run is None:
        if cfg.get('before_first_run', 'warn') == 'warn':
            doc['warnings'].append(f'p{pn} unhandled pre-run line: {t[:60]}')
        return 'pre_run'
    c = cols(ln['words'], cfg)
    for rule in cfg['rows']:
        w = rule['when']
        if not _when(w, ln, c):
            continue
        if 'after' in w and st['last_row'] not in w['after']:
            if rule.get('orphan_issue'):
                run['issues'].append(f'p{pn} orphan {rule["kind"]}: {t[:50]}')
                return 'orphan'
            continue
        return _apply(rule, doc, st, cfg, pn, ln, c) or rule['kind']
    run['issues'].append(f'p{pn} unclassified: {t[:70]}')
    return 'unclassified'


def _apply(rule, doc, st, cfg, pn, ln, c):
    run = st['run']
    kind = rule['kind']
    ws = ln['words']
    if kind == 'skip':
        return
    if kind == 'student':
        words = [w['text'] for w in ws]
        if len(words) <= max(rule['school_word'], rule['grade_word']):
            run['issues'].append(f'p{pn} short student line')
            return 'orphan'
        school = words[rule['school_word']]
        suffix = rule.get('strip_suffix')
        if suffix and school.endswith(suffix):
            school = school[:-len(suffix)]
        name = ' '.join(words[rule['name_from_word']:])
        flags = []
        marks = rule.get('trailing_flags', {})
        while name and name[-1] in marks:
            flags.append(marks[name[-1]])
            name = name[:-1]
        student = dict(school=school, grade=words[rule['grade_word']], name=name, flags=flags, notes=[], page=pn)
        if not run['stops']:
            run['issues'].append(f'p{pn} student before any stop')
            return 'orphan'
        run['stops'][-1]['students'].append(student)
        st.update(last_student=student, last_row='student')
    elif kind == 'note':
        st['last_student']['notes'].append(ln['text'])
        st['last_row'] = 'note'
    elif kind == 'continue_action':
        run['steps'][-1]['action'] += ' ' + c['action']
    elif kind == 'extra_time':
        if run['stops']:
            run['stops'][-1].setdefault('extra_times', []).append(c['time'])
    elif kind == 'continue_stop':
        run['stops'][-1]['raw'] += ' ' + c['desc']
    elif kind == 'stop':
        desc = c['desc']
        m = rule['number']['_re'].match(c[rule['number']['col']])
        fb = rule.get('number_fallback')
        if not m and fb and fb['_when'].match(c[fb['when_col']]):
            mm = fb['_re'].match(c[fb['col']])
            if mm:
                m = mm
                desc = mm.group('rest')
        tm = c['time'] or None
        stop = dict(seq=int(m.group('seq')) if m else None, time=tm, raw=desc, dist=c['dist'], page=pn, students=[])
        run['stops'].append(stop)
        run['steps'].append(dict(kind='stop', seq=stop['seq'], time=tm))
        st.update(last_row='stop', last_student=None)
    elif kind == 'move':
        step = dict(kind='move', time=c['time'] or None, action=c['action'], road=c['desc'], dir=c['dir'] or None,
                    dist=c['dist'], dist_m=dist_m(c['dist'], cfg), page=pn)
        run['steps'].append(step)
        st.update(last_row='move', last_student=None)


def _finish(doc, cfg):
    sn = cfg['stop_name']
    notes = cfg.get('notes', {})
    for r in doc['runs']:
        for s in r['stops']:
            raw = s['raw']
            crossing = False
            load = None
            m = sn['_load'].search(raw)
            if m:
                load = int(m.group('load'))
                crossing = bool(m.groupdict().get('crossing'))
                name = raw[:m.start()].strip()
            else:
                name = raw
                r['issues'].append(f"stop {s['seq']}: no load found in '{raw}'")
            s.update(name=name, load=load, crossing=crossing)
            mm = sn['_qualifier'].search(name)
            s['intersection_qualifier'] = mm.group(1) if mm else None
            if not notes:
                continue
            for student in s['students']:
                kinds = set()
                for n in student['notes']:
                    kinds.add(next((k for k, p in notes.get('_kinds', []) if p.search(n)),
                                   notes.get('default_kind', 'other')))
                student['note_types'] = sorted(kinds)
                student['date_mentions'] = [n for n in student['notes'] if '_date' in notes and notes['_date'].search(n)]


def format_info(cfg):
    return dict(source='config', format_id=cfg['format_id'], config_version=cfg.get('_version', 0),
                config_origin=cfg.get('_source', 'builtin'), config_sha256=cfg['_sha256'],
                engine_version=ENGINE_VERSION)
