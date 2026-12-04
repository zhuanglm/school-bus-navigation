"""开发期验证工具：两个版本解析结果的逐 Run 去标识化对比。

不是正式的差异比对功能。对应 docs/validation/V35-parse-check.md（2026-12-04 版）。
只输出计数和序号，不输出学生姓名、站名、门牌或备注原文。
"""
import difflib


def _stop_key(s):
    return (s['name'], s['load'], s['time'], s['crossing'])


def _step_key(x):
    return (x['action'], x['road'], x['dir'], x['dist']) if x['kind'] == 'move' else ('STOP', x['seq'])


def compare(a, b):
    lines = []
    for ra in a['runs']:
        rb = next((r for r in b['runs'] if r['run'] == ra['run']), None)
        if rb is None:
            lines.append(f"{ra['run']}: missing in second sample")
            continue
        out = []
        for k in ['h_riders', 'h_stops', 'h_start', 'h_end', 'h_minutes', 'h_distance', 'frequency']:
            if ra.get(k) != rb.get(k):
                out.append(f'header {k}: {ra.get(k)} -> {rb.get(k)}')
        sa = [_stop_key(s) for s in ra['stops']]
        sb = [_stop_key(s) for s in rb['stops']]
        if sa != sb:
            sm = difflib.SequenceMatcher(a=sa, b=sb, autojunk=False)
            for tag, i1, i2, j1, j2 in sm.get_opcodes():
                if tag != 'equal':
                    out.append(f'stops {tag}: old #{i1 + 1}-{i2} -> new #{j1 + 1}-{j2}')
        ma = [_step_key(x) for x in ra['steps']]
        mb = [_step_key(x) for x in rb['steps']]
        if ma != mb:
            sm = difflib.SequenceMatcher(a=ma, b=mb, autojunk=False)
            changed = sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in sm.get_opcodes() if tag != 'equal')
            out.append(f'steps changed: {changed} (old {len(ma)}, new {len(mb)})')
        pa = {(st['school'], st['name']): (s['seq'], st) for s in ra['stops'] for st in s['students']}
        pb = {(st['school'], st['name']): (s['seq'], st) for s in rb['stops'] for st in s['students']}
        moved = sum(1 for k in pa.keys() & pb.keys() if _stop_key(next(s for s in ra['stops'] if s['seq'] == pa[k][0]))[0]
                    != _stop_key(next(s for s in rb['stops'] if s['seq'] == pb[k][0]))[0])
        notes = sum(1 for k in pa.keys() & pb.keys() if pa[k][1]['notes'] != pb[k][1]['notes'])
        other = sum(1 for k in pa.keys() & pb.keys()
                    if pa[k][1]['flags'] != pb[k][1]['flags'] or pa[k][1]['grade'] != pb[k][1]['grade'])
        out.append(f'students: removed {len(pa.keys() - pb.keys())}, added {len(pb.keys() - pa.keys())}, '
                   f'changed stop {moved}, notes changed {notes}, flags/grade changed {other}')
        lines.append(f"{ra['run']}:")
        lines.extend('  ' + x for x in out)
    return lines
