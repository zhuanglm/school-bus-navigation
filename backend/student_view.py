"""What the pages may show about students before the system is authorised to show names.

PRD 11: until authorisation, no student name, note or per-student row leaves the
server. Each stop shows only the number of students and how many of them must
be met at the bus, by grade (JK, SK, with KG counted as SK; any other grade is counted, not named).
The full records stay stored (encrypted) for when display is authorised.
"""
import copy

MET_AT_BUS = ('*', 'met_at_bus', 'curbside')
PATROL = ('^', 'bus_patroller', 'patrol')


# Other route-book spellings of the same grade. Some formats write SK as KG.
GRADE_ALIASES = {'KG': 'SK'}


def grade_group(grade):
    g = (grade or '').strip().upper()
    g = GRADE_ALIASES.get(g, g)
    return g if g in ('JK', 'SK') else 'OTHER'


def summary(items):
    """items: (grade, met_at_bus) pairs. Counts only."""
    out = dict(total=0, met_at_bus=dict(JK=0, SK=0, OTHER=0))
    for grade, met in items:
        out['total'] += 1
        if met:
            out['met_at_bus'][grade_group(grade)] += 1
    return out


def parsed_summary(students):
    return summary((s.get('grade'), any(f in MET_AT_BUS for f in s.get('flags') or [])) for s in students or [])


def redact_result(result):
    """A copy of a parse result for the browser: every stop's students replaced by counts."""
    if not isinstance(result, dict):
        return result
    out = copy.deepcopy(result)
    for run in out.get('runs') or []:
        # Run-level comments are free text that may name a student: the browser gets the count only.
        if 'comments' in run:
            run['comment_count'] = len(run.pop('comments') or [])
        for stop in run.get('stops') or []:
            stop['student_summary'] = parsed_summary(stop.get('students'))
            stop.pop('students', None)
    return out
