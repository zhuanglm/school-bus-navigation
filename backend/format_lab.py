"""Format lab: import, trial, review, enable and roll back parser format configs.

docs/PARSER-PLUGINS.md 2.6-2.8 and 4.2. Configs are prepared outside the system
(by hand, or with tools a person chooses) and only imported here; nothing in this
module sends anything to an outside service. Sample PDFs are parsed in the
isolated worker and never stored: a confirmed sample is recorded as its hash and
counts only. One format administrator may review and enable (owner's decision
2026-12-10); reviewer and enabler are recorded separately for a later two-person rule.
"""
import hashlib
import json

from sqlalchemy import func, insert, select, update

from . import parser_engine
from .db import new_id, utcnow, write_tx
from .db.schema import audit_log, parser_configs
from .store import StoreError, user_id

MIN_SAMPLES = 2


def _builtin(format_id):
    return next((c for c in parser_engine.builtin_configs() if c['format_id'] == format_id), None)


def _builtin_text(format_id):
    path = parser_engine.BUILTIN_DIR / f'{format_id}.yaml'
    return path.read_text(encoding='utf-8') if path.exists() else None


def _validation(row):
    return json.loads(row.validation_json or '{}')


def _audit(conn, actor, action, row_id, detail):
    conn.execute(insert(audit_log).values(id=new_id(), at=utcnow(), actor_id=actor, action=action,
                                          object_type='parser_config', object_id=row_id,
                                          detail_json=json.dumps(detail, ensure_ascii=False)))


def _row_view(row, effective_id):
    v = _validation(row)
    samples = v.get('samples', [])
    return dict(id=row.id, format_id=row.format_id, version=row.version, state=row.state, sha256=row.sha256,
                created_at=row.created_at, enabled_at=row.enabled_at, retired_at=row.retired_at,
                effective=row.id == effective_id, samples=samples, ready=_ready(samples)[0],
                missing=_ready(samples)[1])


def _ready(samples):
    """Whether confirmed samples meet docs/PARSER-PLUGINS.md 2.7 (2); returns (ok, what is missing)."""
    good = {s['sha256'] for s in samples if s['detected'] and not s['conflicts'] and s['structure_ok']
            and (s['checks_ok'] or s.get('reason'))}
    missing = []
    if len(good) < MIN_SAMPLES:
        missing.append(dict(code='samples', have=len(good), need=MIN_SAMPLES))
    return not missing, missing


def overview(engine):
    """Every format: its built-in config (if any), every imported version, and which one is in effect."""
    with engine.connect() as conn:
        rows = conn.execute(select(parser_configs).order_by(parser_configs.c.format_id,
                                                            parser_configs.c.version.desc())).all()
    enabled = {r.format_id: r.id for r in rows if r.state == 'ENABLED'}
    formats = {}
    for cfg in parser_engine.builtin_configs():
        formats[cfg['format_id']] = dict(format_id=cfg['format_id'], title=cfg.get('title'),
                                         builtin=dict(sha256=cfg['_sha256'], effective=cfg['format_id'] not in enabled),
                                         versions=[])
    for r in rows:
        f = formats.setdefault(r.format_id, dict(format_id=r.format_id, title=None, builtin=None, versions=[]))
        f['versions'].append(_row_view(r, enabled.get(r.format_id)))
        if f['title'] is None:
            try:
                f['title'] = parser_engine.load_config_text(r.yaml_text).get('title')
            except parser_engine.ConfigError:
                pass
    for f in formats.values():
        f['in_effect'] = 'table' if f['format_id'] in enabled else ('builtin' if f['builtin'] else None)
    return sorted(formats.values(), key=lambda f: f['format_id'])


def import_config(engine, login, text):
    """Check a config prepared outside the system and keep it as a new DRAFT version."""
    try:
        cfg = parser_engine.load_config_text(text)
    except parser_engine.ConfigError as exc:
        raise StoreError('config_invalid', 400, detail=str(exc)) from None
    sha = hashlib.sha256(text.encode()).hexdigest()
    with write_tx(engine) as conn:
        actor = user_id(conn, login)
        same = conn.execute(select(parser_configs).where(parser_configs.c.format_id == cfg['format_id'],
                                                         parser_configs.c.sha256 == sha)).first()
        if same is not None:
            return dict(id=same.id, version=same.version, format_id=same.format_id, existing=True)
        version = (conn.execute(select(func.max(parser_configs.c.version))
                                .where(parser_configs.c.format_id == cfg['format_id'])).scalar() or 0) + 1
        row_id = new_id()
        conn.execute(insert(parser_configs).values(id=row_id, format_id=cfg['format_id'], version=version,
                                                   yaml_text=text, sha256=sha, state='DRAFT', created_by=actor,
                                                   created_at=utcnow(), validation_json='{"samples": []}'))
        _audit(conn, actor, 'parser_config_imported', row_id, dict(format_id=cfg['format_id'], version=version, sha256=sha))
    return dict(id=row_id, version=version, format_id=cfg['format_id'], existing=False)


def config_text(engine, config_id):
    """YAML of an imported version, or of a built-in as 'builtin:<format_id>'."""
    if config_id.startswith('builtin:'):
        text = _builtin_text(config_id.split(':', 1)[1])
        if text is None:
            raise StoreError('not_found', 404)
        return config_id.split(':', 1)[1], text
    with engine.connect() as conn:
        row = conn.execute(select(parser_configs).where(parser_configs.c.id == config_id)).first()
    if row is None:
        raise StoreError('not_found', 404)
    return f'{row.format_id}-v{row.version}', row.yaml_text


def trial_summary(trial, pdf_sha256):
    """What a confirmed sample keeps: hash and counts, never names, stops or roads."""
    result = trial.get('result') or {}
    runs = result.get('runs') or []
    return dict(sha256=pdf_sha256, detected=bool(trial.get('detected')), conflicts=list(trial.get('conflicts') or []),
                parse_status=result.get('status'), error=result.get('error'), run_count=len(runs),
                structure_ok=result.get('status') == 'needs_review' and bool(runs)
                and all(r.get('status') == 'needs_review' for r in runs),
                checks_ok=bool(runs) and all((r.get('checks') or {}).get('ok') for r in runs),
                parser_issues=sum(r.get('parser_issue_count') or 0 for r in runs),
                changed_vs_current=(trial.get('compare') or {}).get('changed'))


def confirm_sample(engine, login, config_id, summary, reason):
    """A person has checked this sample's result against the PDF; record it for this version."""
    reason = (reason or '').strip()[:500]
    with write_tx(engine) as conn:
        actor = user_id(conn, login)
        row = conn.execute(select(parser_configs).where(parser_configs.c.id == config_id)).first()
        if row is None:
            raise StoreError('not_found', 404)
        if row.state not in ('DRAFT', 'TESTED'):
            raise StoreError('config_not_draft', 409)
        if not summary['structure_ok']:
            raise StoreError('sample_structure_failed', 409)
        if not summary['detected'] or summary['conflicts']:
            raise StoreError('sample_detection_failed', 409)
        if not summary['checks_ok'] and not reason:
            raise StoreError('reason_required', 400)
        v = _validation(row)
        samples = [s for s in v.get('samples', []) if s['sha256'] != summary['sha256']]
        samples.append(dict(summary, reason=reason or None, confirmed_by=login, confirmed_at=utcnow()))
        v['samples'] = samples
        state = 'TESTED' if _ready(samples)[0] else 'DRAFT'
        conn.execute(update(parser_configs).where(parser_configs.c.id == config_id)
                     .values(validation_json=json.dumps(v, ensure_ascii=False), state=state,
                             reviewed_by=actor, reviewed_at=utcnow()))
        _audit(conn, actor, 'parser_config_sample_confirmed', config_id,
               dict(sha256=summary['sha256'], checks_ok=summary['checks_ok'], reason=bool(reason)))
    return dict(id=config_id, state=state, samples=len(samples))


def _regression_conflicts(candidate, configs):
    """Synthetic regression samples must each be recognised by exactly the config they were made for."""
    import pdfplumber
    from io import BytesIO
    from .demo_pdf import demo_busplanner_pdf, demo_pdf
    effective = [c for c in configs if c['format_id'] != candidate['format_id']] + [candidate]
    problems = []
    for expected, data in (('voyago-route-directions', demo_pdf()), ('busplanner-run-directions', demo_busplanner_pdf())):
        with pdfplumber.open(BytesIO(data)) as pdf:
            first = pdf.pages[0].extract_text() or ''
        matched = sorted(c['format_id'] for c in parser_engine.detect(effective, first))
        known = any(c['format_id'] == expected for c in effective)
        if (known and matched != [expected]) or (not known and matched):
            problems.append(dict(sample=expected, matched=matched))
    return problems


def enable(engine, login, config_id, database_url):
    """Put a tested version into effect; the version it replaces is retired, not deleted."""
    with engine.connect() as conn:
        row = conn.execute(select(parser_configs).where(parser_configs.c.id == config_id)).first()
    if row is None:
        raise StoreError('not_found', 404)
    if row.state == 'ENABLED':
        return dict(id=row.id, state='ENABLED')
    try:
        cfg = parser_engine.load_config_text(row.yaml_text)
    except parser_engine.ConfigError as exc:
        raise StoreError('config_invalid', 409, detail=str(exc)) from None
    ok, missing = _ready(_validation(row).get('samples', []))
    if not ok:
        raise StoreError('not_ready', 409, missing=missing)
    # Checked before the write transaction: it reads the enabled set on its own connection.
    problems = _regression_conflicts(cfg, parser_engine.enabled_configs(database_url))
    if problems:
        raise StoreError('detection_conflict', 409, problems=problems)
    with write_tx(engine) as conn:
        actor = user_id(conn, login)
        state = conn.execute(select(parser_configs.c.state).where(parser_configs.c.id == config_id)).scalar()
        if state == 'ENABLED':
            return dict(id=config_id, state='ENABLED')
        now = utcnow()
        previous = conn.execute(select(parser_configs.c.id).where(parser_configs.c.format_id == row.format_id,
                                                                   parser_configs.c.state == 'ENABLED')).scalar()
        if previous:
            conn.execute(update(parser_configs).where(parser_configs.c.id == previous)
                         .values(state='RETIRED', retired_at=now))
        conn.execute(update(parser_configs).where(parser_configs.c.id == config_id)
                     .values(state='ENABLED', enabled_by=actor, enabled_at=now, retired_at=None))
        _audit(conn, actor, 'parser_config_enabled', config_id,
               dict(format_id=row.format_id, version=row.version, replaced=previous))
    return dict(id=config_id, state='ENABLED', replaced=previous)


def retire(engine, login, config_id):
    """Take an enabled version out of effect: the built-in config (if any) applies again."""
    with write_tx(engine) as conn:
        actor = user_id(conn, login)
        row = conn.execute(select(parser_configs).where(parser_configs.c.id == config_id)).first()
        if row is None:
            raise StoreError('not_found', 404)
        if row.state != 'ENABLED':
            raise StoreError('config_not_enabled', 409)
        conn.execute(update(parser_configs).where(parser_configs.c.id == config_id)
                     .values(state='RETIRED', retired_at=utcnow()))
        _audit(conn, actor, 'parser_config_retired', config_id, dict(format_id=row.format_id, version=row.version))
    return dict(id=config_id, state='RETIRED', builtin=_builtin(row.format_id) is not None)
