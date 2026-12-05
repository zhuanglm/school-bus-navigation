"""Isolated preview worker; reuse inspected development adapter until formal rewrite."""
import importlib.util
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]


def load(name):
    spec = importlib.util.spec_from_file_location(name, ROOT/'tools/v35-parse-check'/f'{name}.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def parse_preview(path):
    import pdfplumber
    with pdfplumber.open(path) as pdf:
        if not pdf.pages or len(pdf.pages) > 15:
            return dict(status='failed', error='page_limit')
        if any(not p.chars for p in pdf.pages):
            return dict(status='failed', error='text_pdf_required')
        if sum(len(p.chars) for p in pdf.pages) > 500_000:
            return dict(status='failed', error='text_limit')
        first = pdf.pages[0].extract_text() or ''
        if 'Route Directions' not in first or 'Run:' not in first:
            return dict(status='failed', error='unsupported_format')
    parsed = load('parse_voyago').parse(str(path))
    if not parsed['runs']:
        return dict(status='failed', error='no_runs')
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
    return dict(schema_version='preview-0.1', status='needs_review',
                navigation_ready=False, header=parsed['header'], generated=parsed['generated'],
                document_warning_count=len(parsed['warnings']), runs=runs)


def main():
    # Limits apply to this child process only, never to Gunicorn or other apps.
    import resource
    resource.setrlimit(resource.RLIMIT_CPU, (20, 20))
    if sys.platform.startswith('linux'):
        resource.setrlimit(resource.RLIMIT_AS, (768*1024*1024, 768*1024*1024))
    try:
        result = parse_preview(Path(sys.argv[1]))
        if result.get('runs'):
            from .map_builder import add_maps
            try:
                add_maps(result)
            except Exception:
                result['map_error'] = 'map_generation_failed'
    except Exception:
        # Do not echo filenames, PDF contents or exception messages to HTTP/logs.
        result = dict(status='failed', error='parse_failed')
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
