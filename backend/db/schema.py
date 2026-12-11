"""First-release persistence schema (docs/PERSISTENCE-PLAN.md, 32 tables; 0003 adds location_library, 0004 parser_configs and version_run_notes, 0005 draft archive columns).

Written with SQLAlchemy Core only so the same metadata can later target
PostgreSQL. Identifiers are application generated UUIDv7 text, timestamps are
UTC ISO-8601 text. Student personal fields are stored only as AES-GCM
ciphertext (backend/crypto.py); coordinates and geometry are ordinary columns
protected by authorisation (ARCHITECTURE 8.2.1).

The table definitions here are the source for Alembic autogeneration only; the
migration files carry their own frozen copy plus the trigger DDL.
"""
from sqlalchemy import (Boolean, CheckConstraint, Column, Float, ForeignKey, Index, Integer,
                        LargeBinary, MetaData, PrimaryKeyConstraint, Table, Text, UniqueConstraint,
                        text)

NAMING = {
    'ix': 'ix_%(table_name)s_%(column_0_N_name)s',
    'uq': 'uq_%(table_name)s_%(column_0_N_name)s',
    'ck': 'ck_%(table_name)s_%(constraint_name)s',
    'fk': 'fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s',
    'pk': 'pk_%(table_name)s',
}
metadata = MetaData(naming_convention=NAMING)

BODY_GROUPS = ('MINIVAN', 'MINIBUS', 'BIG_YELLOW', 'UNKNOWN')
CONTENT_STATES = ('DRAFT', 'FROZEN')
LIFECYCLE_STATES = ('DRAFT', 'PENDING_EFFECTIVE', 'ACTIVE', 'SUPERSEDED', 'REVOKED', 'NEEDS_REVIEW')
POINT_ROLES = ('STOP', 'TURN', 'SCHOOL_ENTRY', 'SCHOOL_EXIT', 'SCHOOL_STOP')
LOCATION_STATES = ('UNLOCATED', 'HAS_CANDIDATES', 'PENDING_REVIEW', 'CONFIRMED')
CHECK_STATES = ('NOT_CHECKED', 'QUEUED', 'RUNNING', 'PASSED', 'CONFLICT', 'FAILED', 'STALE')
JOB_STATES = ('QUEUED', 'RUNNING', 'SUCCEEDED', 'CONFLICT', 'FAILED', 'EXPIRED', 'SUPERSEDED')
CONFLICT_KINDS = ('MULTI_CANDIDATE', 'MISSING_ROAD', 'DISCONNECTED', 'DIRECTION', 'TURN_RESTRICTION',
                  'U_TURN', 'DATE_AMBIGUOUS', 'MISSING_BASIS', 'DISTANCE_MISMATCH', 'UNLOCATED',
                  'ORDER_UNCLEAR', 'BASELINE_CHANGED', 'CHECK_NOT_IMPLEMENTED', 'SOURCE_MISMATCH', 'OTHER')


def enum_check(column, values, nullable=False):
    allowed = ', '.join(f"'{v}'" for v in values)
    expr = f"{column} IN ({allowed})"
    return CheckConstraint(f"{column} IS NULL OR {expr}" if nullable else expr, name=f'{column}_enum')


def pk():
    return Column('id', Text, primary_key=True)


def ts(name, nullable=False):
    return Column(name, Text, nullable=nullable)


def nonblank(column):
    return CheckConstraint(f"length(trim({column})) > 0", name=f'{column}_nonblank')


def fk(name, target, nullable=False, ondelete=None):
    return Column(name, Text, ForeignKey(target, ondelete=ondelete), nullable=nullable)


def coord_pair(lon, lat, name):
    return CheckConstraint(
        f"(({lon} IS NULL) = ({lat} IS NULL)) AND ({lon} IS NULL OR ({lon} BETWEEN -180 AND 180 "
        f"AND {lat} BETWEEN -90 AND 90))", name=name)


# --- Organisation and users (5) -------------------------------------------------
transport_authorities = Table(
    'transport_authorities', metadata, pk(),
    Column('code', Text, nullable=False, unique=True), Column('name', Text, nullable=False),
    Column('region', Text), Column('timezone', Text, nullable=False, server_default='America/Toronto'),
    Column('status', Text, nullable=False, server_default='ACTIVE'), ts('created_at'),
    nonblank('code'), enum_check('status', ('ACTIVE', 'INACTIVE')))

operators = Table(
    'operators', metadata, pk(),
    Column('code', Text, nullable=False, unique=True), Column('name', Text, nullable=False),
    # Maintained aliases used for exact PDF operator matching (PRD 2.4); a
    # separate operator_aliases table is deferred until aliases get editors.
    Column('aliases_json', Text, nullable=False, server_default='[]'),
    Column('status', Text, nullable=False, server_default='ACTIVE'), ts('created_at'),
    nonblank('code'), enum_check('status', ('ACTIVE', 'INACTIVE')))

authority_operators = Table(
    'authority_operators', metadata, pk(),
    fk('authority_id', 'transport_authorities.id'), fk('operator_id', 'operators.id'),
    Column('status', Text, nullable=False, server_default='ACTIVE'), ts('created_at'),
    UniqueConstraint('authority_id', 'operator_id'), enum_check('status', ('ACTIVE', 'INACTIVE')))

users = Table(
    'users', metadata, pk(),
    Column('login', Text, nullable=False, unique=True), Column('email', Text), Column('display_name', Text),
    Column('ui_language', Text, nullable=False, server_default='zh'),
    Column('status', Text, nullable=False, server_default='ACTIVE'), ts('created_at'),
    nonblank('login'), enum_check('status', ('ACTIVE', 'DISABLED')),
    enum_check('ui_language', ('zh', 'en', 'fr')))

org_memberships = Table(
    'org_memberships', metadata, pk(),
    fk('user_id', 'users.id'), fk('authority_operator_id', 'authority_operators.id'),
    ts('starts_at'), ts('ends_at', nullable=True), Column('is_current', Boolean, nullable=False),
    UniqueConstraint('user_id', 'authority_operator_id', 'starts_at'))
Index('uq_org_memberships_current', org_memberships.c.user_id, org_memberships.c.authority_operator_id,
      unique=True, sqlite_where=text('is_current = 1'), postgresql_where=text('is_current'))

# --- Source files and processing (5) -------------------------------------------
source_files = Table(
    'source_files', metadata, pk(),
    # Metadata only: the PDF itself is parsed from a private temporary file and
    # deleted afterwards; it is never stored long term (ARCHITECTURE 8.2.2).
    Column('sha256', Text, nullable=False), Column('size_bytes', Integer, nullable=False),
    Column('page_count', Integer), Column('pdf_producer', Text),
    fk('uploaded_by', 'users.id'), ts('uploaded_at'),
    fk('authority_operator_id', 'authority_operators.id'),
    Column('disposition', Text, nullable=False, server_default='PENDING'),
    Column('temp_state', Text, nullable=False, server_default='PENDING'), ts('temp_cleaned_at', nullable=True),
    CheckConstraint("length(sha256) = 64", name='sha256_len'),
    enum_check('disposition', ('PENDING', 'ACCEPTED', 'REJECTED', 'QUARANTINED')),
    enum_check('temp_state', ('PENDING', 'CLEANED')))
Index('ix_source_files_sha256', source_files.c.sha256)

parse_results = Table(
    'parse_results', metadata, pk(),
    fk('source_file_id', 'source_files.id'),
    Column('adapter', Text, nullable=False), Column('adapter_version', Text, nullable=False),
    Column('schema_version', Text, nullable=False),
    # Upload header and context only (encrypted); no Run content, no students, no PDF.
    Column('enc_payload', LargeBinary, nullable=False), Column('key_version', Integer, nullable=False),
    Column('validation_json', Text, nullable=False, server_default='{}'), ts('created_at'))

processing_jobs = Table(
    'processing_jobs', metadata, pk(),
    Column('kind', Text, nullable=False), Column('state', Text, nullable=False),
    fk('owner_id', 'users.id'), fk('source_file_id', 'source_files.id', nullable=True),
    fk('version_id', 'trip_versions.id', nullable=True, ondelete='CASCADE'),
    Column('token_hash', Text), Column('input_revision', Integer), Column('input_hash', Text),
    Column('payload_json', Text, nullable=False, server_default='{}'), Column('error_code', Text),
    Column('attempts', Integer, nullable=False, server_default='0'),
    ts('created_at'), ts('started_at', nullable=True), ts('finished_at', nullable=True),
    ts('expires_at', nullable=True),
    enum_check('kind', ('UPLOAD_PARSE', 'ROUTE_RECHECK')), enum_check('state', JOB_STATES),
    CheckConstraint("kind <> 'ROUTE_RECHECK' OR (version_id IS NOT NULL AND input_revision IS NOT NULL)",
                    name='recheck_target'))
Index('ix_processing_jobs_queue', processing_jobs.c.kind, processing_jobs.c.state, processing_jobs.c.created_at)

upload_runs = Table(
    'upload_runs', metadata, pk(),
    fk('source_file_id', 'source_files.id'), fk('parse_result_id', 'parse_results.id'),
    fk('processing_job_id', 'processing_jobs.id', nullable=True),
    Column('run_index', Integer, nullable=False), Column('run_label', Text, nullable=False),
    Column('validation_state', Text, nullable=False), Column('outcome', Text, nullable=False),
    fk('workspace_version_id', 'trip_versions.id', nullable=True, ondelete='SET NULL'),
    fk('resolved_version_id', 'trip_versions.id', nullable=True, ondelete='SET NULL'),
    Column('default_body_group', Text, nullable=False),
    Column('default_wheelchair', Boolean), Column('default_source', Text, nullable=False),
    ts('created_at'),
    UniqueConstraint('parse_result_id', 'run_index'), nonblank('run_label'),
    CheckConstraint('run_index >= 0', name='run_index_nonneg'),
    enum_check('validation_state', ('PASSED', 'STRUCTURE_FAILED', 'SOURCE_MISMATCH', 'WARNINGS')),
    enum_check('outcome', ('PENDING', 'DRAFT', 'REUSED', 'PARSE_FAILED', 'REJECTED')),
    enum_check('default_body_group', BODY_GROUPS),
    enum_check('default_source', ('UPLOAD_FORM', 'PDF', 'PLATFORM_DEFAULT')))

idempotency_records = Table(
    'idempotency_records', metadata, pk(),
    fk('actor_id', 'users.id'), Column('scope', Text, nullable=False),
    Column('resource_id', Text, nullable=False), Column('idem_key', Text, nullable=False),
    Column('request_hash', Text, nullable=False), Column('status_code', Integer, nullable=False),
    # Receipt only: ids, revisions, states and times. Never student data.
    Column('response_json', Text, nullable=False), ts('created_at'),
    UniqueConstraint('actor_id', 'scope', 'resource_id', 'idem_key'),
    nonblank('idem_key'), CheckConstraint('length(idem_key) <= 128', name='idem_key_len'))

# --- Trips, versions, authorisation (9) ----------------------------------------
school_years = Table(
    'school_years', metadata, pk(),
    Column('code', Text, nullable=False, unique=True),
    Column('starts_on', Text), Column('ends_on', Text),
    Column('status', Text, nullable=False, server_default='ACTIVE'),
    CheckConstraint("code GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'", name='code_format'),
    enum_check('status', ('ACTIVE', 'CLOSED')))

schools = Table(
    'schools', metadata, pk(),
    fk('authority_id', 'transport_authorities.id'),
    Column('code', Text, nullable=False), Column('name', Text), ts('created_at'),
    UniqueConstraint('authority_id', 'code'), nonblank('code'))

areas = Table(
    'areas', metadata, pk(),
    fk('authority_id', 'transport_authorities.id'),
    Column('code', Text, nullable=False), Column('name', Text, nullable=False),
    Column('is_unassigned', Boolean, nullable=False, server_default=text('0')),
    UniqueConstraint('authority_id', 'code'), nonblank('code'))
Index('uq_areas_unassigned', areas.c.authority_id, unique=True,
      sqlite_where=text('is_unassigned = 1'), postgresql_where=text('is_unassigned'))

trips = Table(
    'trips', metadata, pk(),
    # Business identity (ARCHITECTURE 2.3): every part is NOT NULL and
    # normalised; unknown area points at the authority's "unassigned" row.
    fk('authority_operator_id', 'authority_operators.id'), fk('school_year_id', 'school_years.id'),
    fk('area_id', 'areas.id'), Column('main_route', Text, nullable=False),
    Column('full_run', Text, nullable=False), Column('shift', Text, nullable=False),
    fk('created_by', 'users.id'), ts('created_at'),
    UniqueConstraint('authority_operator_id', 'school_year_id', 'area_id', 'main_route', 'full_run', 'shift'),
    nonblank('main_route'), nonblank('full_run'),
    CheckConstraint('main_route = upper(trim(main_route)) AND full_run = upper(trim(full_run))',
                    name='identity_normalised'),
    enum_check('shift', ('AM', 'MIDDAY', 'PM', 'OTHER', 'UNKNOWN')))

vehicle_routing_profiles = Table(
    'vehicle_routing_profiles', metadata, pk(),
    Column('code', Text, nullable=False), Column('version', Integer, nullable=False),
    Column('body_group', Text, nullable=False), Column('wheelchair_accessible', Boolean),
    Column('u_turn_policy', Text, nullable=False),
    # Unknown physical parameters stay unknown; no invented defaults.
    Column('params_json', Text, nullable=False, server_default='{}'), ts('created_at'),
    UniqueConstraint('code', 'version'), enum_check('body_group', BODY_GROUPS),
    enum_check('u_turn_policy', ('FORBID_PUBLIC_ROAD', 'EVIDENCE_REQUIRED')),
    CheckConstraint('version >= 1', name='version_positive'))

trip_versions = Table(
    'trip_versions', metadata, pk(),
    fk('trip_id', 'trips.id'), Column('version_no', Integer, nullable=False),
    fk('upload_run_id', 'upload_runs.id', nullable=True), fk('parse_result_id', 'parse_results.id', nullable=True),
    fk('base_version_id', 'trip_versions.id', nullable=True),
    Column('content_state', Text, nullable=False, server_default='DRAFT'),
    Column('lifecycle_state', Text, nullable=False, server_default='DRAFT'),
    Column('draft_revision', Integer, nullable=False, server_default='1'),
    Column('calibration_revision', Integer, nullable=False, server_default='0'),
    Column('source_semantic_hash', Text, nullable=False), Column('final_content_hash', Text),
    Column('format_version', Text, nullable=False),
    # Header facts keep raw and normalised values; no student data here.
    Column('header_json', Text, nullable=False, server_default='{}'),
    Column('body_group_pdf_raw', Text), Column('body_group_confirmed', Text, nullable=False),
    Column('wheelchair_confirmed', Boolean), Column('vehicle_basis', Text),
    fk('vehicle_profile_id', 'vehicle_routing_profiles.id', nullable=True),
    Column('vehicle_profile_snapshot_json', Text), Column('effective_from', Text),
    fk('created_by', 'users.id'), ts('created_at'),
    fk('saved_by', 'users.id', nullable=True), ts('saved_at', nullable=True),
    fk('approved_by', 'users.id', nullable=True), ts('approved_at', nullable=True),
    fk('activated_by', 'users.id', nullable=True), ts('activated_at', nullable=True),
    Column('retention_expire_at', Text),
    # A draft replaced by a newer upload of the same trip leaves review: kept as history, never edited again.
    ts('archived_at', nullable=True), Column('replaced_by_version_id', Text),
    UniqueConstraint('trip_id', 'version_no'),
    enum_check('content_state', CONTENT_STATES), enum_check('lifecycle_state', LIFECYCLE_STATES),
    enum_check('body_group_confirmed', BODY_GROUPS),
    CheckConstraint("(content_state = 'DRAFT') = (lifecycle_state = 'DRAFT')", name='state_consistent'),
    CheckConstraint("content_state = 'DRAFT' OR (final_content_hash IS NOT NULL AND approved_by IS NOT NULL "
                    "AND approved_at IS NOT NULL AND vehicle_profile_snapshot_json IS NOT NULL)",
                    name='frozen_complete'),
    CheckConstraint('draft_revision >= 1 AND calibration_revision >= 0', name='revisions'),
    CheckConstraint("effective_from IS NULL OR effective_from GLOB "
                    "'[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'", name='effective_from_format'))
Index('uq_trip_versions_one_active', trip_versions.c.trip_id, unique=True,
      sqlite_where=text("lifecycle_state = 'ACTIVE'"), postgresql_where=text("lifecycle_state = 'ACTIVE'"))
Index('ix_trip_versions_creator_state', trip_versions.c.created_by, trip_versions.c.content_state)

version_schools = Table(
    'version_schools', metadata,
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'), fk('school_id', 'schools.id'),
    PrimaryKeyConstraint('version_id', 'school_id'))

version_dates = Table(
    'version_dates', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    Column('kind', Text, nullable=False), Column('raw_text', Text), Column('normalized', Text),
    Column('timezone', Text), Column('state', Text, nullable=False),
    Column('source_page', Integer), Column('source_line', Integer),
    fk('confirmed_by', 'users.id', nullable=True), ts('confirmed_at', nullable=True),
    enum_check('kind', ('PDF_GENERATED', 'EFFECTIVE_CHANGE', 'NOTE_DATE')),
    enum_check('state', ('PARSED', 'INFERRED', 'CONFIRMED', 'MISSING', 'AMBIGUOUS')),
    CheckConstraint("state IN ('MISSING', 'AMBIGUOUS') OR normalized IS NOT NULL", name='normalized_present'))

trip_grants = Table(
    'trip_grants', metadata, pk(),
    fk('user_id', 'users.id'), fk('trip_id', 'trips.id'), fk('school_year_id', 'school_years.id'),
    Column('source_type', Text, nullable=False), fk('source_upload_run_id', 'upload_runs.id', nullable=True),
    Column('basis_json', Text, nullable=False), ts('valid_from'), ts('valid_until', nullable=True),
    ts('revoked_at', nullable=True), Column('revoke_reason', Text), ts('created_at'),
    UniqueConstraint('user_id', 'trip_id', 'source_upload_run_id'),
    enum_check('source_type', ('UPLOAD',)),
    CheckConstraint("source_type <> 'UPLOAD' OR source_upload_run_id IS NOT NULL", name='upload_source'))
Index('ix_trip_grants_user_trip', trip_grants.c.user_id, trip_grants.c.trip_id)

# --- Route content (6) ----------------------------------------------------------
version_steps = Table(
    'version_steps', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    Column('step_seq', Integer, nullable=False), Column('kind', Text, nullable=False),
    Column('source_page', Integer), Column('source_line', Integer), Column('raw_text', Text),
    UniqueConstraint('version_id', 'step_seq'), CheckConstraint('step_seq >= 1', name='step_seq_positive'),
    enum_check('kind', ('STOP', 'MOVE')))

version_stops = Table(
    'version_stops', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'), fk('step_id', 'version_steps.id', ondelete='CASCADE'),
    Column('stop_seq', Integer, nullable=False), Column('planned_time_raw', Text), Column('planned_time', Text),
    Column('extra_time_raw', Text), Column('name_raw', Text, nullable=False), Column('base_name', Text),
    Column('location_note', Text), Column('corner', Text), Column('crossing', Boolean),
    Column('rider_count', Integer), Column('curb_side', Text, nullable=False, server_default='UNKNOWN'),
    Column('source_page', Integer), Column('bbox_json', Text),
    UniqueConstraint('version_id', 'stop_seq'), UniqueConstraint('step_id'),
    enum_check('curb_side', ('LEFT', 'RIGHT', 'UNKNOWN')))

version_moves = Table(
    'version_moves', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'), fk('step_id', 'version_steps.id', ondelete='CASCADE'),
    Column('prev_stop_seq', Integer), Column('next_stop_seq', Integer), Column('time_raw', Text),
    Column('action_raw', Text, nullable=False), Column('action', Text, nullable=False),
    Column('road_raw', Text), Column('direction', Text), Column('distance_raw', Text),
    Column('distance_m', Float), Column('source_page', Integer),
    UniqueConstraint('step_id'),
    CheckConstraint('distance_m IS NULL OR distance_m >= 0', name='distance_nonneg'))

version_points = Table(
    'version_points', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    Column('point_role', Text, nullable=False),
    fk('stop_id', 'version_stops.id', nullable=True, ondelete='CASCADE'),
    fk('move_id', 'version_moves.id', nullable=True, ondelete='CASCADE'),
    Column('step_seq', Integer, nullable=False),
    Column('display_label', Text),  # e.g. "17b": display only, never an identity
    fk('selected_candidate_id', 'point_candidates.id', nullable=True),
    Column('selected_lon', Float), Column('selected_lat', Float),
    Column('location_state', Text, nullable=False, server_default='UNLOCATED'),
    fk('current_decision_id', 'point_decisions.id', nullable=True),
    Column('road_binding_json', Text), ts('updated_at'),
    # Automatic check result (migration 0002): never a user decision.
    Column('auto_state', Text), Column('auto_lon', Float), Column('auto_lat', Float),
    Column('auto_detail_json', Text), Column('auto_rule', Text), Column('auto_input_hash', Text),
    ts('auto_checked_at', nullable=True),
    enum_check('point_role', POINT_ROLES), enum_check('location_state', LOCATION_STATES),
    coord_pair('selected_lon', 'selected_lat', 'selected_coords'),
    CheckConstraint("location_state <> 'CONFIRMED' OR (selected_lon IS NOT NULL AND current_decision_id IS NOT NULL)",
                    name='confirmed_has_position'),
    CheckConstraint("point_role LIKE 'SCHOOL_%' OR stop_id IS NOT NULL OR move_id IS NOT NULL",
                    name='anchored_to_source'))
Index('ix_version_points_version', version_points.c.version_id, version_points.c.step_seq)

version_segments = Table(
    'version_segments', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    fk('from_point_id', 'version_points.id', ondelete='CASCADE'),
    fk('to_point_id', 'version_points.id', ondelete='CASCADE'),
    Column('step_from', Integer, nullable=False), Column('step_to', Integer, nullable=False),
    Column('edges_json', Text), Column('geometry_json', Text),
    Column('check_state', Text, nullable=False, server_default='NOT_CHECKED'),
    Column('input_revision', Integer), Column('input_hash', Text),
    Column('network_version', Text), Column('profile_version', Text), Column('algorithm_version', Text),
    ts('checked_at', nullable=True),
    UniqueConstraint('version_id', 'from_point_id', 'to_point_id'),
    enum_check('check_state', CHECK_STATES),
    CheckConstraint('step_from <= step_to', name='step_order'))

conflicts = Table(
    'conflicts', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    Column('object_type', Text, nullable=False), Column('object_id', Text),
    Column('kind', Text, nullable=False), Column('blocking', Boolean, nullable=False),
    Column('state', Text, nullable=False, server_default='OPEN'),
    Column('detail_json', Text, nullable=False, server_default='{}'),
    Column('resolution', Text), Column('basis', Text),
    fk('resolved_by', 'users.id', nullable=True), ts('resolved_at', nullable=True),
    Column('input_revision', Integer), ts('created_at'),
    enum_check('object_type', ('POINT', 'SEGMENT', 'DATE', 'VERSION', 'STEP')),
    enum_check('kind', CONFLICT_KINDS),
    enum_check('state', ('OPEN', 'RESOLVED', 'ACCEPTED_WITH_BASIS', 'SUPERSEDED')),
    CheckConstraint("state = 'OPEN' OR state = 'SUPERSEDED' OR (length(trim(coalesce(basis, ''))) > 0 "
                    "AND resolved_by IS NOT NULL)", name='resolution_has_basis'))
Index('ix_conflicts_open', conflicts.c.version_id, conflicts.c.state)

# --- Point decisions (2) --------------------------------------------------------
point_candidates = Table(
    'point_candidates', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    fk('point_id', 'version_points.id', ondelete='CASCADE'),
    Column('lon', Float, nullable=False), Column('lat', Float, nullable=False),
    Column('source_type', Text, nullable=False),
    Column('reference_only', Boolean, nullable=False, server_default=text('0')),
    Column('label', Text), Column('source_step_seq', Integer),
    Column('evidence_json', Text, nullable=False, server_default='{}'),
    Column('network_version', Text), Column('algorithm_version', Text), Column('input_revision', Integer),
    fk('inherited_decision_id', 'point_decisions.id', nullable=True), ts('created_at'),
    coord_pair('lon', 'lat', 'coords'),
    enum_check('source_type', ('INTERSECTION', 'ADDRESS', 'ROUTE_BOOK_DISTANCE', 'INHERITED',
                               'MAP_REFERENCE', 'SCHOOL_ACCESS', 'OTHER')),
    CheckConstraint("source_type <> 'MAP_REFERENCE' OR reference_only = 1", name='map_reference_only'))

point_decisions = Table(
    'point_decisions', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    fk('point_id', 'version_points.id', ondelete='CASCADE'),
    Column('action', Text, nullable=False), fk('candidate_id', 'point_candidates.id', nullable=True),
    Column('lon', Float), Column('lat', Float), Column('role_snapshot', Text, nullable=False),
    Column('entry_exit_json', Text), Column('previous_json', Text),
    Column('basis_json', Text, nullable=False), fk('actor_id', 'users.id'), ts('decided_at'),
    Column('revision_before', Integer, nullable=False), Column('revision_after', Integer, nullable=False),
    Column('operation_id', Text, nullable=False),
    fk('inherited_decision_id', 'point_decisions.id', nullable=True),
    UniqueConstraint('version_id', 'operation_id'),
    enum_check('action', ('SAVE_SELECTION', 'CONFIRM', 'REOPEN')),
    coord_pair('lon', 'lat', 'coords'),
    CheckConstraint("action = 'REOPEN' OR lon IS NOT NULL", name='position_required'),
    CheckConstraint('revision_after = revision_before + 1', name='revision_step'))

# --- Students (2) ---------------------------------------------------------------
version_students = Table(
    'version_students', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    fk('stop_id', 'version_stops.id', ondelete='CASCADE'),
    Column('seq', Integer, nullable=False),
    # Name and any in-scope personal fields: AES-GCM blob bound to this row.
    Column('enc_payload', LargeBinary, nullable=False), Column('key_version', Integer, nullable=False),
    fk('school_id', 'schools.id', nullable=True), Column('grade', Text),
    Column('curbside', Boolean, nullable=False, server_default=text('0')),
    Column('patrol', Boolean, nullable=False, server_default=text('0')),
    UniqueConstraint('stop_id', 'seq'))
Index('ix_version_students_stop', version_students.c.version_id, version_students.c.stop_id)

version_student_notes = Table(
    'version_student_notes', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    fk('student_id', 'version_students.id', ondelete='CASCADE'),
    Column('enc_note', LargeBinary, nullable=False), Column('key_version', Integer, nullable=False),
    Column('suggested_category', Text, nullable=False, server_default='NONE'),
    Column('category_state', Text, nullable=False, server_default='PENDING_CONFIRMATION'),
    enum_check('suggested_category', ('MEDICAL', 'DATE', 'RIDE_CHANGE', 'OTHER', 'NONE')),
    enum_check('category_state', ('PENDING_CONFIRMATION', 'CONFIRMED')))

# --- Compiled data and audit (3) -----------------------------------------------
nav_ready_segments = Table(
    'nav_ready_segments', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'), Column('seq', Integer, nullable=False),
    fk('from_point_id', 'version_points.id'), fk('to_point_id', 'version_points.id'),
    fk('source_move_id', 'version_moves.id', nullable=True),
    Column('maneuver_action', Text), Column('heading_dir', Text),
    Column('from_lon', Float, nullable=False), Column('from_lat', Float, nullable=False),
    Column('to_lon', Float, nullable=False), Column('to_lat', Float, nullable=False),
    Column('geometry_json', Text), Column('geofence_radius_m', Float),
    UniqueConstraint('version_id', 'seq'),
    coord_pair('from_lon', 'from_lat', 'from_coords'), coord_pair('to_lon', 'to_lat', 'to_coords'))

manual_edits = Table(
    'manual_edits', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    Column('object_type', Text, nullable=False), Column('object_id', Text, nullable=False),
    Column('field', Text, nullable=False),
    Column('before_json', Text), Column('after_json', Text),
    # Sensitive before/after values go here encrypted instead of the JSON columns.
    Column('enc_before', LargeBinary), Column('enc_after', LargeBinary), Column('key_version', Integer),
    Column('basis', Text), fk('actor_id', 'users.id'), Column('operation_id', Text),
    fk('decision_id', 'point_decisions.id', nullable=True), ts('created_at'),
    CheckConstraint('(enc_before IS NULL AND enc_after IS NULL) OR key_version IS NOT NULL',
                    name='encrypted_has_key'))

audit_log = Table(
    'audit_log', metadata, pk(),
    ts('at'), fk('actor_id', 'users.id', nullable=True), Column('action', Text, nullable=False),
    Column('object_type', Text), Column('object_id', Text),
    Column('version_id', Text),  # no FK: the audit trail outlives deleted drafts
    Column('operation_id', Text), Column('detail_json', Text, nullable=False, server_default='{}'),
    nonblank('action'))
Index('ix_audit_log_object', audit_log.c.object_type, audit_log.c.object_id)

# --- Shared library of confirmed positions (migration 0003, PRD 8.1) -------------
# Plain text, no student data. A hit is offered as a candidate; a person confirms it.
location_library = Table(
    'location_library', metadata, pk(),
    fk('authority_id', 'transport_authorities.id'),
    Column('kind', Text, nullable=False), Column('match_key', Text, nullable=False),
    Column('name_raw', Text, nullable=False), Column('role', Text, nullable=False),
    Column('lon', Float, nullable=False), Column('lat', Float, nullable=False), Column('approach_dir', Text),
    fk('source_version_id', 'trip_versions.id', ondelete='CASCADE'),
    fk('source_point_id', 'version_points.id', ondelete='CASCADE'),
    fk('decision_id', 'point_decisions.id', ondelete='CASCADE'),
    fk('confirmed_by', 'users.id'), ts('confirmed_at'), Column('rule_version', Text, nullable=False),
    ts('created_at'), ts('retired_at', nullable=True),
    enum_check('kind', ('ADDRESS', 'INTERSECTION', 'SCHOOL', 'NAME')),
    coord_pair('lon', 'lat', 'coords'))
Index('ix_location_library_key', location_library.c.authority_id, location_library.c.match_key)

# docs/PARSER-PLUGINS.md 2.6: versions of declarative format configs. At most one ENABLED
# version per format; it replaces the built-in config of the same format_id. Reviewer and
# enabler are recorded separately so a two-person rule can be added later; one person may
# do both for now (owner's decision 2026-12-10). Configs hold patterns only, no student data.
parser_configs = Table(
    'parser_configs', metadata, pk(),
    Column('format_id', Text, nullable=False), Column('version', Integer, nullable=False),
    Column('yaml_text', Text, nullable=False), Column('sha256', Text, nullable=False),
    Column('state', Text, nullable=False),
    fk('created_by', 'users.id'), ts('created_at'),
    fk('reviewed_by', 'users.id', nullable=True), ts('reviewed_at', nullable=True),
    fk('enabled_by', 'users.id', nullable=True), ts('enabled_at', nullable=True),
    ts('retired_at', nullable=True), Column('validation_json', Text),
    UniqueConstraint('format_id', 'version'),
    enum_check('state', ('DRAFT', 'TESTED', 'ENABLED', 'RETIRED')),
    CheckConstraint("state <> 'ENABLED' OR (enabled_by IS NOT NULL AND enabled_at IS NOT NULL)", name='enabled_recorded'))
Index('ux_parser_configs_enabled', parser_configs.c.format_id, unique=True,
      sqlite_where=text("state = 'ENABLED'"), postgresql_where=text("state = 'ENABLED'"))

# Run-level comments in the route book (for example BusPlanner "Comment 1"). Free text that may
# name a student or a medical need, so it is stored encrypted like student notes (PRD 11) and
# reaches the browser only as a count until display is authorised.
version_run_notes = Table(
    'version_run_notes', metadata, pk(),
    fk('version_id', 'trip_versions.id', ondelete='CASCADE'),
    Column('enc_note', LargeBinary, nullable=False), Column('key_version', Integer, nullable=False),
    UniqueConstraint('version_id'))

# --- Sign-in (ARCHITECTURE 8.4) ------------------------------------------------
# A provider identity (provider + its stable subject) maps to one user. E-mail and name are
# contact/display details only, never used to find or merge an account.
user_identities = Table(
    'user_identities', metadata, pk(),
    fk('user_id', 'users.id'), Column('provider', Text, nullable=False), Column('subject', Text, nullable=False),
    Column('email', Text), Column('display_name', Text), ts('created_at'), ts('last_login_at'),
    UniqueConstraint('provider', 'subject'), nonblank('subject'), enum_check('provider', ('google',)))

# One sign-in attempt or one pending registration: short lived, used once, bound to the browser
# that started it (only hashes of the state, browser and registration tokens are stored).
oidc_login_states = Table(
    'oidc_login_states', metadata, pk(),
    Column('purpose', Text, nullable=False), Column('provider', Text, nullable=False),
    Column('state_hash', Text, nullable=False, unique=True), Column('browser_hash', Text, nullable=False),
    Column('nonce', Text), Column('code_verifier', Text),
    Column('subject', Text), Column('email', Text), Column('display_name', Text),
    ts('created_at'), ts('expires_at'), ts('consumed_at', nullable=True),
    enum_check('purpose', ('LOGIN', 'REGISTER')))

user_sessions = Table(
    'user_sessions', metadata, pk(),
    Column('token_hash', Text, nullable=False, unique=True), fk('user_id', 'users.id'),
    Column('method', Text, nullable=False), ts('created_at'), ts('expires_at'), ts('revoked_at', nullable=True),
    enum_check('method', ('google', 'password')))

TABLE_COUNT = 38
assert len(metadata.tables) == TABLE_COUNT, sorted(metadata.tables)
