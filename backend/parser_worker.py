"""Isolated preview worker: generic parser engine plus the enabled format configs (docs/PARSER-PLUGINS.md)."""
import importlib.util
import json
import os
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'tools/v35-parse-check'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_preview(path, configs=None, trace=None):
    import pdfplumber
    from . import parser_engine
    if configs is None:
        configs = parser_engine.enabled_configs(os.environ.get('SCHOOL_NAV_DATABASE_URL'))
    with pdfplumber.open(path) as pdf:
        if not pdf.pages or len(pdf.pages) > 15:
            return dict(status='failed', error='page_limit')
        if any(not p.chars for p in pdf.pages):
            return dict(status='failed', error='text_pdf_required')
        if sum(len(p.chars) for p in pdf.pages) > 500_000:
            return dict(status='failed', error='text_limit')
        first = pdf.pages[0].extract_text() or ''
    matched = parser_engine.detect(configs, first)
    if not matched:
        return dict(status='failed', error='unsupported_format')
    if len(matched) > 1:
        # Two configs claim the same file: their detection is too broad. Never pick one.
        return dict(status='failed', error='format_conflict')
    cfg = matched[0]
    parsed = parser_engine.parse(str(path), cfg, trace)
    if not parsed['runs']:
        return dict(status='failed', error='no_runs')
    # route_totals is the only check in the engine's list so far (Voyago's redundant totals).
    validator = load('validate')
    runs = []
    for run in parsed['runs']:
        needed = ['h_stops', 'h_riders', 'h_distance', 'h_start', 'h_end']
        # Keep an incomplete Run visible without dropping healthy siblings.
        if any(k not in run for k in needed):
            runs.append(dict(run=run['run'], status='parse_failed',
                             error='incomplete_header', stops=[], steps=[]))
            continue
        try:
            checks = validator.check({'runs': [run]})[0]
        except (ValueError, TypeError, KeyError):
            runs.append(dict(run=run['run'], status='parse_failed',
                             error='invalid_fields', stops=[], steps=[]))
            continue
        # Never return parser diagnostics verbatim: they may quote source text.
        issue_count = len(run.pop('issues', []))
        steps = run['steps']
        for index, step in enumerate(steps, 1):
            step['step_seq'] = index
            if step['kind'] == 'move':
                before = next((s['seq'] for s in reversed(steps[:index-1]) if s['kind']=='stop'), None)
                after = next((s['seq'] for s in steps[index:] if s['kind']=='stop'), None)
                step['between_stops'] = [before, after]
        run.update(status='needs_review', parser_issue_count=issue_count, checks=checks)
        runs.append(run)
    return dict(schema_version='preview-0.1', status='needs_review', format=parser_engine.format_info(cfg),
                navigation_ready=False, header=parsed['header'], generated=parsed['generated'],
                document_warning_count=len(parsed['warnings']), runs=runs)


def diff_paths(old, new, path=''):
    """Where two preview results differ, as paths only (values may hold student data)."""
    if isinstance(old, dict) and isinstance(new, dict):
        out = []
        for k in sorted(set(old) | set(new), key=str):
            if k == 'format' and not path:
                continue
            if k not in old or k not in new:
                out.append(f'{path}.{k}'.lstrip('.'))
            else:
                out += diff_paths(old[k], new[k], f'{path}.{k}')
        return out
    if isinstance(old, list) and isinstance(new, list):
        out = [] if len(old) == len(new) else [f'{path}.length'.lstrip('.')]
        for i, (a, b) in enumerate(zip(old, new)):
            out += diff_paths(a, b, f'{path}[{i}]')
        return out
    return [] if old == new else [path.lstrip('.')]


def trial(path, yaml_text, configs=None):
    """Format lab: parse a sample with a draft config, without touching any saved data.

    Reports whether the draft recognises the file, which other configs also claim it,
    how each line was classified (student and unknown lines masked), and, when the
    format already has an effective config, where the draft's result differs from it.
    """
    import pdfplumber
    from . import parser_engine
    try:
        cfg = parser_engine.load_config_text(yaml_text)
    except parser_engine.ConfigError as exc:
        return dict(status='failed', error='config_invalid', detail=str(exc))
    if configs is None:
        configs = parser_engine.enabled_configs(os.environ.get('SCHOOL_NAV_DATABASE_URL'))
    with pdfplumber.open(path) as pdf:
        first = (pdf.pages[0].extract_text() or '') if pdf.pages else ''
    others = [c for c in configs if c['format_id'] != cfg['format_id']]
    current = next((c for c in configs if c['format_id'] == cfg['format_id']), None)
    trace = []
    result = parse_preview(path, configs=[cfg], trace=trace)
    compare = None
    if current is not None and current['_sha256'] != cfg['_sha256']:
        before = parse_preview(path, configs=[current])
        paths = diff_paths(before, result)
        compare = dict(against=parser_engine.format_info(current), changed=len(paths), paths=paths[:200])
    return dict(status='done', format_id=cfg['format_id'], config_sha256=cfg['_sha256'],
                detected=bool(parser_engine.detect([cfg], first)),
                conflicts=[c['format_id'] for c in parser_engine.detect(others, first)],
                result=result, trace=trace, compare=compare)


def library_positions(authority, runs):
    """Confirmed positions for this upload's stops, read from the app's database (None when unavailable)."""
    url = os.environ.get('SCHOOL_NAV_DATABASE_URL')
    if not url:
        return {}
    try:
        from sqlalchemy import create_engine
        from .location_library import preview_positions
        engine = create_engine(url)
        try:
            with engine.connect() as conn:
                return preview_positions(conn, authority, runs)
        finally:
            engine.dispose()
    except Exception:
        return None


def main():
    # Limits apply to this child process only, never to Gunicorn or other apps.
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    if sys.platform.startswith('linux'):
        resource.setrlimit(resource.RLIMIT_AS, (768*1024*1024, 768*1024*1024))
    try:
        if len(sys.argv) == 4 and sys.argv[2] == '--trial':
            print(json.dumps(trial(Path(sys.argv[1]), Path(sys.argv[3]).read_text(encoding='utf-8')),
                             ensure_ascii=False))
            return
        result = parse_preview(Path(sys.argv[1]))
        if result.get('runs'):
            from .map_builder import add_maps
            # --authority CODE: the app has checked the transport authority and company for this upload.
            authority = sys.argv[3] if len(sys.argv) == 4 and sys.argv[2] == '--authority' else None
            places = library_positions(authority, result['runs']) if authority else {}
            if places is None:
                result['library_error'] = 'library_unavailable'
            try:
                add_maps(result, library=places or {})
            except Exception:
                result['map_error'] = 'map_generation_failed'
    except Exception:
        # Do not echo filenames, PDF contents or exception messages to HTTP/logs.
        result = dict(status='failed', error='parse_failed')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
