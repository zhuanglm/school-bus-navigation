"""开发期验证工具：V35 解析结果的 11 项交叉校验。

不是正式解析器的校验模块，也不是完整验收测试。对应 docs/validation/V35-parse-check.md（2026-12-04 版）。
输出只含计数、序号和数值，不含学生姓名、站名或备注。
"""
import re
from datetime import datetime

DIRS = {'N', 'S', 'E', 'W', 'NE', 'NW', 'SE', 'SW'}
ACTIONS = {'Start', 'End', 'Continue', 'Left', 'Right', 'Straight', 'Slight Left', 'Slight Right',
           'Sharp Left', 'Sharp Right', 'U-Turn', 'Enter Roundabout'}
# "First Exit", "Second Exit", ... out of a roundabout: the exit number is the instruction, never read as a
# left or right turn (roundabouts differ in size and number of exits).
EXIT_ACTION = re.compile(r'^(First|Second|Third|Fourth|Fifth|Sixth|Seventh|Eighth|\d+(st|nd|rd|th)) Exit$')
TIME_TOLERANCE_MIN = 5


def tmin(s):
    t = datetime.strptime(s, '%I:%M %p')
    return t.hour * 60 + t.minute


def dm(s):
    v, u = s.split()
    return float(v) * (1000 if u == 'km' else 1)


def half_unit_m(s):
    """该距离原文按小数位能表达的最大舍入误差（米）。"""
    v, u = s.split()
    dec = len(v.split('.')[1]) if '.' in v else 0
    return 0.5 * 10 ** (-dec) * (1000 if u == 'km' else 1)


def check(d):
    """对每个 Run 执行 11 项校验，返回去标识化的结果列表。

    距离合计同时给出两种判断：报告使用的原始阈值（1% 或 50 米，无依据，仅为复现原结论），
    以及 ARCHITECTURE.md 第 4 节的舍入容差。
    """
    out = []
    for r in d['runs']:
        iss = []
        # Parser diagnostics may contain student data. Propagate only the count,
        # but never let numeric agreement conceal lost/unclassified source text.
        parser_issue_count = len(r.get('issues', []))
        if parser_issue_count:
            iss.append(f'unresolved parser issues: {parser_issue_count}')
        stops = r['stops']
        seqs = [s['seq'] for s in stops]
        if seqs != list(range(1, len(stops) + 1)):
            iss.append(f'stop seq not contiguous: {seqs}')
        if r['h_stops'] != len(stops):
            iss.append(f"header Stops {r['h_stops']} != parsed {len(stops)}")
        # 学校站按站名关键词判断：已知局限，正式版改为按版式位置和学校代码判断
        sch = [s for s in stops if 'ACC' in s['name'] or 'SCHOOL' in s['name']]
        home = [s for s in stops if s not in sch]
        # A Run may serve several schools (a high school and its intermediate wing, one stop each):
        # together the school stops carry every rider.
        sch_load = sum(s['load'] or 0 for s in sch)
        if sch and sch_load != r['h_riders']:
            iss.append(f"school stops load {sch_load} != Riders {r['h_riders']}")
        tot = sum(s['load'] or 0 for s in home)
        if tot != r['h_riders']:
            iss.append(f"sum home-stop loads {tot} != Riders {r['h_riders']}")
        nstud = sum(len(s['students']) for s in home)
        if nstud != r['h_riders']:
            iss.append(f"student rows {nstud} != Riders {r['h_riders']}")
        for s in home:
            if s['load'] != len(s['students']):
                iss.append(f"stop #{s['seq']} load {s['load']} != {len(s['students'])} student rows")
        moves = [x for x in r['steps'] if x['kind'] == 'move']
        dsum = sum(x['dist_m'] or 0 for x in moves)
        hd = dm(r['h_distance'])
        dev = abs(dsum - hd)
        tol = half_unit_m(r['h_distance']) + sum(half_unit_m(x['dist']) for x in moves if x['dist_m'] is not None)
        if dev > max(50, 0.01 * hd):
            iss.append(f"sum segment dist {dsum / 1000:.2f} km vs header {hd / 1000:.2f} km")
        times = [x['time'] for x in r['steps'] if x.get('time')]
        mins = [tmin(t) for t in times]
        if any(b < a for a, b in zip(mins, mins[1:])):
            iss.append('times not monotonic')
        # Header and row times are rounded separately (2:23 PM + 24.9 min = 2:48 PM in the header, 2:47 PM on
        # the End row): differences up to TIME_TOLERANCE_MIN minutes are not an inconsistency.
        if not times or abs(tmin(times[0]) - tmin(r['h_start'])) > TIME_TOLERANCE_MIN:
            iss.append('first time != header start')
        if not times or abs(tmin(times[-1]) - tmin(r['h_end'])) > TIME_TOLERANCE_MIN:
            iss.append('last time != header end')
        for i, x in enumerate(r['steps'], 1):
            if x['kind'] != 'move':
                continue
            if x['action'] not in ACTIONS and not EXIT_ACTION.match(x['action'] or ''):
                iss.append(f"step {i}: unknown action")
            if x['action'] != 'End' and x['dir'] not in DIRS:
                iss.append(f"step {i}: bad dir")
            if x['dist_m'] is None:
                iss.append(f"step {i}: bad distance")
        prev = None
        for i, x in enumerate(r['steps'], 1):
            if x['kind'] == 'move':
                if x['action'] == 'Continue' and prev and x['road'] != prev:
                    iss.append(f"step {i}: Continue on a different road than previous step")
                prev = x['road']
        nonstd = [s['seq'] for s in home if not re.match(r'^(\d+ .+|.+ AT .+)$', s['name'])]
        warnings = [f'non-standard stop name at stop #{n}' for n in nonstd]
        out.append(dict(
            run=r['run'], ok=not iss, issues=iss, warnings=warnings,
            parser_issue_count=parser_issue_count,
            stops=len(stops), steps=len(r['steps']), moves=len(moves),
            untimed_moves=sum(1 for x in moves if not x['time']),
            student_rows=nstud, riders=r['h_riders'],
            header_distance=r['h_distance'], segment_sum_m=round(dsum, 2),
            deviation_m=round(dev, 2), rounding_tolerance_m=round(tol, 2),
            within_rounding_tolerance=dev <= tol))
    return out
