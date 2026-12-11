"""Idempotent reference data: platform organisations, one user, profiles.

Only platform configuration goes here (organisations, the unassigned area,
the current school-year code, conservative vehicle routing profiles v1). No
routes, stops or students are ever seeded; design/run-library sample runs are
fiction and must not become business data.
"""
import json

from sqlalchemy import select

from . import new_id, utcnow, write_tx
from .schema import (areas, authority_operators, operators, org_memberships, school_years,
                     transport_authorities, users, vehicle_routing_profiles)

# Big Yellow / unknown: never a U-turn on a public road. Smaller bodies may be
# relaxed only with capability config plus route-book and road evidence
# (ARCHITECTURE 5.1.1); dimensions stay unknown rather than invented.
PROFILES_V1 = (('BIG_YELLOW', 'FORBID_PUBLIC_ROAD'), ('UNKNOWN', 'FORBID_PUBLIC_ROAD'),
               ('MINIBUS', 'EVIDENCE_REQUIRED'), ('MINIVAN', 'EVIDENCE_REQUIRED'))


def _get_or_insert(conn, table, match, values):
    row = conn.execute(select(table.c.id).filter_by(**match)).first()
    if row:
        return row.id
    ident = new_id()
    conn.execute(table.insert().values(id=ident, **match, **values))
    return ident


def seed(engine, org_context, user_login, school_year='2026-27'):
    now = utcnow()
    with write_tx(engine) as conn:
        authority_ids = {}
        for a in org_context['authorities']:
            authority_ids[a['code']] = _get_or_insert(
                conn, transport_authorities, dict(code=a['code']),
                dict(name=a['name'], timezone=a.get('timezone', 'America/Toronto'), created_at=now))
            _get_or_insert(conn, areas, dict(authority_id=authority_ids[a['code']], code='UNASSIGNED'),
                           dict(name='未划分', is_unassigned=True))
        user_id = _get_or_insert(conn, users, dict(login=user_login), dict(created_at=now))
        for o in org_context['operators']:
            op_id = _get_or_insert(conn, operators, dict(code=o['code']),
                                   dict(name=o['name'], aliases_json=json.dumps(o.get('aliases', [])),
                                        created_at=now))
            for code in o.get('authorities', []):
                pair = _get_or_insert(conn, authority_operators,
                                      dict(authority_id=authority_ids[code], operator_id=op_id),
                                      dict(created_at=now))
                if not conn.execute(select(org_memberships.c.id).where(
                        org_memberships.c.user_id == user_id,
                        org_memberships.c.authority_operator_id == pair,
                        org_memberships.c.is_current.is_(True))).first():
                    conn.execute(org_memberships.insert().values(
                        id=new_id(), user_id=user_id, authority_operator_id=pair, starts_at=now, is_current=True))
        # Exact school-year dates are still open (PRD 15 item 3): code only.
        _get_or_insert(conn, school_years, dict(code=school_year), {})
        for body, policy in PROFILES_V1:
            _get_or_insert(conn, vehicle_routing_profiles, dict(code=f'{body}-DEFAULT', version=1),
                           dict(body_group=body, u_turn_policy=policy, created_at=now))
    return user_id
