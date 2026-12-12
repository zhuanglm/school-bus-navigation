"""开发期验证工具：Voyago 路书坐标解析脚本（V35 样本验证用）。

不是正式解析器，也不是完整验收测试。对应 docs/validation/V35-parse-check.md（2026-12-04 版）。
解析结果含学生姓名和备注，只能保存在私有目录，不能提交到仓库。入口见 run_checks.py。

Development-time verification tool, not the production parser.
"""
import pdfplumber, re, json, sys
from collections import OrderedDict

COL = dict(time=(0,80), action=(80,138), desc=(138,360), dir=(360,470), dist=(470,600))
TIME_RE = re.compile(r'^\d{1,2}:\d{2}$')
DIRS = {'N','S','E','W','NE','NW','SE','SW'}
MED_KW = re.compile(r'ASTHMA|INHALER|EPI ?PEN|ALLERG|ANAPHYL|SEIZURE|EPILEP|DIABET|INSULIN|MEDICAL|MEDICATION|HEART', re.I)
DATE_KW = re.compile(r'EFFECTIVE|\bTILL\b|\bUNTIL\b|\bSTARTING\b|\bAS OF\b|\b(JAN|FEB|MAR|APR|MAY|JUN|JUL|AUG|SEP|OCT|NOV|DEC)[A-Z]*\b|\b\d{1,2}(ST|ND|RD|TH)\b', re.I)

GLUED = ('Start', 'Continue', 'Left', 'Right', 'Straight', 'Slight', 'Sharp', 'U-Turn', 'End', 'Exit')

def lines_of(page):
    words = []
    for w in page.extract_words(extra_attrs=['fontname']):
        b = COL['action'][1]
        if (w['x0'] < b < w['x1'] and
                w['text'].startswith(GLUED)):
            # Only split action-like words, not header times crossing this x.
            ch = [c for c in page.chars if abs(c['top']-w['top'])<2 and w['x0']-0.5 <= c['x0'] < w['x1'] and c['text'].strip()]
            ch.sort(key=lambda c:c['x0'])
            left = [c for c in ch if c['x0'] < b]; right = [c for c in ch if c['x0'] >= b]
            # Split after the action word when an upper-case road name follows ("ExitKANATA" -> Exit | KANATA).
            prefix = max((p for p in GLUED if w['text'].startswith(p)), key=len)
            if ''.join(c['text'] for c in ch) == w['text'] and w['text'][len(prefix):len(prefix)+1].isupper():
                left, right = ch[:len(prefix)], ch[len(prefix):]
            if left and right:
                for part in (left, right):
                    words.append(dict(w, text=''.join(c['text'] for c in part), x0=part[0]['x0'], x1=part[-1]['x1'], split_boundary=True))
                continue
        words.append(w)
    rows = OrderedDict()
    for w in sorted(words, key=lambda w:(round(w['top']), w['x0'])):
        key = None
        for k in rows:
            if abs(k - w['top']) < 3: key = k; break
        if key is None: key = w['top']; rows[key] = []
        rows[key].append(w)
    out = []
    for top, ws in rows.items():
        ws.sort(key=lambda w: w['x0'])
        out.append(dict(top=top, words=ws, text=' '.join(w['text'] for w in ws),
                        bold=all('Bold' in w['fontname'] for w in ws), x0=ws[0]['x0']))
    return out

def cols(ws):
    c = {k: [] for k in COL}
    for w in ws:
        for k,(a,b) in COL.items():
            if a <= w['x0'] < b: c[k].append(w['text']); break
    return {k: ' '.join(' '.join(v).split()) for k,v in c.items()}

def dist_m(s):
    m = re.match(r'^([\d.]+)\s*(m|km)$', s.strip())
    if not m: return None
    v = float(m.group(1)); return v*1000 if m.group(2)=='km' else v

def parse(path):
    doc = dict(file=path.split('/')[-1], header={}, runs=[], legend=None, generated=set(), warnings=[])
    run = None; last_row = None; last_student = None; pending_time_only = False
    with pdfplumber.open(path) as pdf:
        for pn, page in enumerate(pdf.pages, 1):
            for ln in lines_of(page):
                t = ln['text']; ws = ln['words']
                if t.startswith('Route Directions'): continue
                if t.startswith('Route:'):  # "Route: V44" or "Route: V06 Run: ASE.109"
                    doc['header']['route'] = re.search(r'Route:\s*(\S+)', t).group(1); continue
                m = re.match(r'^Generated: (.+?) (\d+) of (\d+)$', t)
                if m: doc['generated'].add(m.group(1)); continue
                if t.startswith('Driver:'):
                    for k in ['Operator','Capacity','Vehicle']:
                        mm = re.search(k+r':\s*(\S+)', t); doc['header'][k.lower()] = mm.group(1) if mm else None
                    continue
                if run is None and t.startswith('Description:'): doc['header']['description']=t[12:].strip(); continue
                if run is None and t.startswith('Schools:'): doc['header']['schools']=t[8:].strip(); continue
                if '= Met at Bus' in t: doc['legend'] = t; continue
                m = re.match(r'^Run: (\S+)(?:\s+Description: (.*?))?(?:\s+Frequency: (\S+))?$', t)
                if m:
                    run = dict(run=m.group(1), description=m.group(2), frequency=m.group(3), page_start=pn, steps=[], stops=[], issues=[])
                    doc['runs'].append(run); last_row=None; last_student=None; continue
                if run and t.startswith('Riders:'):  # each field by its key, in any order
                    def field(p, typ=str):
                        mm = re.search(p, t); return typ(mm.group(1)) if mm else None
                    run.update(h_riders=field(r'Riders:\s*(\d+)', int), h_stops=field(r'Stops:\s*(\d+)', int),
                               h_start=field(r'Start Time:\s*(\d+:\d+ [AP]M)'), h_end=field(r'End Time:\s*(\d+:\d+ [AP]M)'),
                               h_minutes=field(r'\(([\d.]+) min\)', float), h_distance=field(r'Distance:\s*([\d.]+ k?m)')); continue
                if run and t.startswith('Schools:'): run['schools']=t[8:].strip(); continue
                if t.startswith('Time Action Description'): continue
                if run is None: doc['warnings'].append(f'p{pn} unhandled pre-run line: {t[:60]}'); continue
                c = cols(ws)
                # student line: "WCR: 12  Last, First"
                m = re.match(r'^([A-Z]{2,4}): (\S+)$', c['time'] + (' '+c['action'] if c['action'] else '')) if ws[0]['x0']<30 else None
                if ws[0]['x0'] < 30 and re.match(r'^[A-Z]{2,4}:$', ws[0]['text']):
                    school = ws[0]['text'][:-1]; grade = ws[1]['text']
                    name = ' '.join(w['text'] for w in ws[2:])
                    flags = []
                    while name and name[-1] in '*^': flags.append({'*':'met_at_bus','^':'bus_patroller'}[name[-1]]); name=name[:-1]
                    st = dict(school=school, grade=grade, name=name, flags=flags, notes=[], page=pn)
                    if not run['stops']: run['issues'].append(f'p{pn} student before any stop'); continue
                    run['stops'][-1]['students'].append(st); last_student = st; last_row='student'; continue
                # note line: regular font, starts at desc column ~146 (a wider note from ~134), no time
                if not ln['bold'] and 130 <= ws[0]['x0'] < 160 and not c['time']:
                    if last_student is None or last_row not in ('student','note'):
                        run['issues'].append(f'p{pn} orphan note: {t[:50]}'); continue
                    last_student['notes'].append(t); last_row='note'; continue
                # action continuation (e.g. "Sharp" / "Right")
                if not c['time'] and c['action'] and not c['desc'] and not c['dir'] and not c['dist'] and last_row=='step':
                    run['steps'][-1]['action'] += ' ' + c['action']; continue
                # time-only line (second time at school stop)
                if c['time'] and not c['action'] and not c['desc']:
                    if run['stops']: run['stops'][-1].setdefault('extra_times', []).append(c['time'])
                    continue
                # stop-name continuation: bold, starts at desc col
                if ln['bold'] and not c['time'] and not c['action'] and c['desc'] and last_row=='stop':
                    run['stops'][-1]['raw'] += ' ' + c['desc']; continue
                if c['action'] or c['time']:
                    action = c['action']; tm = c['time'] or None
                    if action.startswith('Stop'):
                        m2 = re.match(r'^Stop\s*(\d+)$', action)
                        desc = c['desc']
                        # occasionally the stop number lands in the desc column (e.g. "Stop 10 <STREET>")
                        if not m2:
                            m3 = re.match(r'^Stop$', action); mm = re.match(r'^(\d+)\s+(.*)$', desc)
                            if m3 and mm: m2 = mm; desc = mm.group(2)
                        stop = dict(seq=int(m2.group(1)) if m2 else None, time=tm, raw=desc, dist=c['dist'], page=pn, students=[])
                        run['stops'].append(stop); run['steps'].append(dict(kind='stop', seq=stop['seq'], time=tm)); last_row='stop'; last_student=None; continue
                    step = dict(kind='move', time=tm, action=action, road=c['desc'], dir=c['dir'] or None, dist=c['dist'], dist_m=dist_m(c['dist']), page=pn)
                    run['steps'].append(step); last_row='step'; last_student=None; continue
                run['issues'].append(f'p{pn} unclassified: {t[:70]}')
    # post-process stop names: trailing (load) and (C)
    for r in doc['runs']:
        for s in r['stops']:
            raw = s['raw']; crossing = False; load=None
            m = re.search(r'\s*\((\d+)\)\s*(\(C\))?\s*(?:Eff:.*)?$', raw)
            if m:
                load = int(m.group(1)); crossing = bool(m.group(2)); name = raw[:m.start()].strip()
            else:
                name = raw; r['issues'].append(f"stop {s['seq']}: no load found in '{raw}'")
            s.update(name=name, load=load, crossing=crossing)
            mm = re.search(r'\((NW|NE|SW|SE|N|S|E|W)\)', name); s['intersection_qualifier'] = mm.group(1) if mm else None
            for st in s['students']:
                st['note_types'] = sorted({('medical' if MED_KW.search(n) else 'admin') for n in st['notes']})
                st['date_mentions'] = [n for n in st['notes'] if DATE_KW.search(n)]
    doc['generated'] = sorted(doc['generated'])
    return doc

# 没有命令行入口：请用 run_checks.py，它不把含学生信息的结果写入仓库目录。
