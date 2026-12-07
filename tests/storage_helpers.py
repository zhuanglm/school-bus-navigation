"""Shared fixtures for storage tests: a migrated temp database and test keys."""
import base64
import os
from pathlib import Path
import tempfile

from alembic import command

from backend.crypto import FieldCipher
from backend.db import make_engine, new_id, utcnow, write_tx
from backend.db.schema import (school_years, trip_versions, trips, areas, authority_operators,
                               vehicle_routing_profiles)
from backend.db.seed import seed
from backend.manage import alembic_config

ORG = {'authorities': [{'code': 'OSTA', 'name': 'Test Authority'}],
       'operators': [{'code': 'VOYAGO', 'name': 'Voyago', 'aliases': ['VOYAGO'], 'authorities': ['OSTA']}]}


def make_cipher(versions=(1,)):
    return FieldCipher({v: bytes([v]) * 32 for v in versions})


class StorageCase:
    def make_db(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'nav.sqlite3'
        self.url = f'sqlite:///{self.path}'
        command.upgrade(alembic_config(self.url), 'head')
        self.engine = make_engine(self.url)
        self.user = seed(self.engine, ORG, 'tester')
        with self.engine.connect() as conn:
            self.ao = conn.execute(authority_operators.select()).first().id
            self.sy = conn.execute(school_years.select()).first().id
            self.area = conn.execute(areas.select()).first().id
            self.profile = conn.execute(vehicle_routing_profiles.select().where(
                vehicle_routing_profiles.c.body_group == 'BIG_YELLOW')).first().id

    def drop_db(self):
        self.engine.dispose()
        self.tmp.cleanup()

    def make_trip(self, run='ISA.001'):
        trip = new_id()
        with write_tx(self.engine) as conn:
            conn.execute(trips.insert().values(
                id=trip, authority_operator_id=self.ao, school_year_id=self.sy, area_id=self.area,
                main_route='ISA', full_run=run, shift='AM', created_by=self.user, created_at=utcnow()))
        return trip

    def make_version(self, trip, version_no=1, **extra):
        version = new_id()
        with write_tx(self.engine) as conn:
            conn.execute(trip_versions.insert().values(
                id=version, trip_id=trip, version_no=version_no, source_semantic_hash='h' * 64,
                format_version='test', body_group_confirmed='BIG_YELLOW', created_by=self.user,
                created_at=utcnow(), **extra))
        return version

    def freeze(self, version, lifecycle='ACTIVE', effective_from=None):
        with write_tx(self.engine) as conn:
            conn.execute(trip_versions.update().where(trip_versions.c.id == version).values(
                content_state='FROZEN', lifecycle_state=lifecycle, final_content_hash='f' * 64,
                approved_by=self.user, approved_at=utcnow(), vehicle_profile_id=self.profile,
                vehicle_profile_snapshot_json='{}', effective_from=effective_from))
