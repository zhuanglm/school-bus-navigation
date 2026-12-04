"""开发期验证工具：复现 docs/validation/V35-parse-check.md（2026-12-04 版）的检查结果。

不是正式解析器，也不是完整验收测试。以后把校验逻辑迁入正式测试套件时，替换或归档本目录。

用法：
    python3 run_checks.py --samples /私有/样本目录
    SCHOOL_NAV_SAMPLE_DIR=/私有/样本目录 python3 run_checks.py

样本目录里按 SHA-256 识别 S1、S2，文件名不限。缺少样本或依赖时输出“未执行”并以退出码 2 结束，
不会显示通过。只打印计数、序号和数值；含学生信息的解析结果默认不落盘。

退出码：0 无未处理解析异常且与报告一致；1 检查未通过或与报告不一致；2 未执行。
"""
import argparse
import hashlib
import json
import os
import sys
from pathlib import Path

REPORT = 'docs/validation/V35-parse-check.md (2026-12-04)'
SAMPLES = {
    'S1': 'cd4412b31a05a25989a9c2fd33573e1f1fdde3476b2c67b5c3d016308038be88',
    'S2': 'd069b04c4fcec642415260905976acfb7d1dfb36f57da095a617cc750beff62c',
}
# 报告第 4 节的数值：(站点, 步骤行, 学生行, 表头距离, 分段合计, 偏差, 舍入容差)
EXPECTED = {
    ('S1', 'WCR.005'): (19, 59, 45, '32.45 km', 32443.42, 6.58, 86.29),
    ('S1', 'ISA.001'): (7, 27, 67, '5.87 km', 5870.40, 0.40, 16.17),
    ('S1', 'WCR.105'): (19, 59, 45, '32.58 km', 32561.17, 18.83, 86.29),
    ('S1', 'ISA.101'): (7, 25, 65, '5.55 km', 5551.05, 1.05, 16.16),
    ('S2', 'WCR.005'): (19, 59, 45, '32.45 km', 32443.42, 6.58, 86.29),
    ('S2', 'ISA.001'): (7, 25, 67, '5.5 km', 5498.04, 1.96, 61.16),
    ('S2', 'WCR.105'): (19, 59, 45, '32.58 km', 32561.17, 18.83, 86.29),
    ('S2', 'ISA.101'): (7, 25, 65, '5.55 km', 5551.05, 1.05, 16.16),
}
REPO_ROOT = Path(__file__).resolve().parents[2]


def not_run(reason):
    print(f'未执行（NOT RUN）：{reason}')
    print(f'对应报告：{REPORT}。没有执行检查，不代表通过。')
    sys.exit(2)


def sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        for chunk in iter(lambda: f.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def main():
    ap = argparse.ArgumentParser(description='V35 解析验证（开发期验证工具）')
    ap.add_argument('--samples', default=os.environ.get('SCHOOL_NAV_SAMPLE_DIR'),
                    help='私有样本目录，也可用环境变量 SCHOOL_NAV_SAMPLE_DIR')
    ap.add_argument('--dump-dir', help='可选：把完整解析结果（含学生信息）写到这个私有目录，不能在仓库内')
    args = ap.parse_args()

    if not args.samples:
        not_run('没有指定样本目录（--samples 或 SCHOOL_NAV_SAMPLE_DIR）')
    sample_dir = Path(args.samples).expanduser()
    if not sample_dir.is_dir():
        not_run(f'样本目录不存在：{sample_dir}')
    if args.dump_dir:
        dump = Path(args.dump_dir).expanduser().resolve()
        if dump == REPO_ROOT or REPO_ROOT in dump.parents:
            not_run('--dump-dir 在仓库目录内，拒绝写出含学生信息的文件')

    found = {}
    for p in sorted(sample_dir.glob('*.pdf')):
        digest = sha256(p)
        for sid, want in SAMPLES.items():
            if digest == want:
                found[sid] = p
    missing = [sid for sid in SAMPLES if sid not in found]
    if missing:
        not_run(f'样本目录中缺少 {", ".join(missing)}（按 SHA-256 识别）')

    try:
        import pdfplumber  # noqa: F401
    except ImportError:
        not_run('缺少依赖 pdfplumber，见 requirements.txt')

    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from parse_voyago import parse
    from validate import check
    from compare import compare

    print(f'对应报告：{REPORT}')
    print('开发期验证工具，不是正式解析器或完整验收测试。\n')
    docs = {}
    mismatches = []
    for sid in SAMPLES:
        d = parse(str(found[sid]))
        docs[sid] = d
        if args.dump_dir:
            dump.mkdir(parents=True, exist_ok=True)
            with open(dump / f'{sid}.json', 'w') as f:
                json.dump(d, f, indent=1, ensure_ascii=False, default=list)
        print(f'== {sid}  runs={len(d["runs"])}  parser warnings={len(d["warnings"])}')
        # Current document-level parser warnings are unhandled source lines,
        # not the non-blocking validation hints in validate.py. No silent waiver.
        if d['warnings']:
            mismatches.append((sid, 'unhandled_document_lines'))
        for r in d['runs']:
            if r['issues']:
                print(f'  {r["run"]}: parser issues={len(r["issues"])}')
        results = check(d)
        for x in results:
            got = (x['stops'], x['steps'], x['student_rows'], x['header_distance'],
                   x['segment_sum_m'], x['deviation_m'], x['rounding_tolerance_m'])
            exp = EXPECTED.get((sid, x['run']))
            same = exp is not None and got == exp
            verdict = '通过' if x['ok'] else '未通过'
            print(f'  {x["run"]}: 11 项校验 {verdict}; issues={len(x["issues"])}; '
                  f'stops={x["stops"]} steps={x["steps"]} moves={x["moves"]} untimed={x["untimed_moves"]} '
                  f'students={x["student_rows"]}/{x["riders"]} dist={x["header_distance"]} '
                  f'sum={x["segment_sum_m"]} dev={x["deviation_m"]} tol={x["rounding_tolerance_m"]} '
                  f'within_tol={x["within_rounding_tolerance"]}; 与报告{"一致" if same else "不一致"}')
            for i in x['issues']:
                print(f'    issue: {i}')
            if not (same and x['ok'] and x['within_rounding_tolerance']):
                mismatches.append((sid, x['run']))
        missing_runs = {k for k in EXPECTED if k[0] == sid} - {(sid, x['run']) for x in results}
        mismatches.extend(sorted(missing_runs))

    print('\n== S1 -> S2 对比（去标识化）')
    for line in compare(docs['S1'], docs['S2']):
        print('  ' + line)

    if mismatches:
        print(f'\n结果：检查未通过或与报告不一致 {mismatches}')
        sys.exit(1)
    print(f'\n结果：{len(EXPECTED)} 个 Run 无未处理解析异常，均通过 11 项校验和舍入容差，与报告一致。')


if __name__ == '__main__':
    main()
