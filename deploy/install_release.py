"""Install one release of the School Navigation backend with persistence.

Run on the Oracle host as `ubuntu` (uses `sudo -n`), from an unpacked source
tree of the commit being deployed:

  python3 deploy/install_release.py --source /tmp/school-nav-src --commit <sha> \
      --maps-from <private OSM map dir> [--backup-recipients <age public key file>] [--dry-run]

What it does, in order (details and rollback: deploy/PERSISTENCE.md):
 1. creates the no-login `schoolnav` account if missing;
 2. copies the source to /opt/school-nav/releases/<sha> (root:schoolnav, 0750/0640,
    executables keep their execute bit) and builds a fresh venv there;
 3. copies private map data to /srv/school-nav/maps with the same read-only modes,
    without loosening /home/ubuntu;
 4. moves the service environment file to /etc/school-nav/upload.env (root 0600),
    writes backup.env, creates field key v1 in /etc/credstore/school-nav if none exists;
 5. installs the units, runs migrate + seed as schoolnav, and proves through a
    real transient systemd unit that schoolnav can read code, maps and keys;
 6. switches /opt/school-nav/current, restarts, checks health; on any failure
    restores the previous link, units and drop-in and restarts the old service.
Never prints key material, passwords or data.
"""
import argparse
import datetime
import json
from pathlib import Path
import shlex
import subprocess
import sys
import time
import urllib.request
import base64

OPT = Path('/opt/school-nav')
MAPS = Path('/srv/school-nav/maps')
ETC = Path('/etc/school-nav')
CREDS = Path('/etc/credstore/school-nav')
STATE = Path('/var/lib/school-nav')
BACKUPS = Path('/var/backups/school-nav')
UNITS = ('school-nav-upload.service', 'school-nav-backup.service', 'school-nav-backup.timer',
         'school-nav-backup-failed.service', 'school-nav-recheck.service')
OLD_ENV = Path('/home/ubuntu/.school-nav-upload.env')
OLD_DROPIN = Path('/etc/systemd/system/school-nav-upload.service.d/real.conf')
DB_URL = f'sqlite:///{STATE}/db/nav.sqlite3'
DRY = False


def run(*args, check=True, capture=False, input=None):
    print('+', ' '.join(shlex.quote(str(a)) for a in args))
    if DRY:
        return subprocess.CompletedProcess(args, 0, '', '')
    return subprocess.run([str(a) for a in args], check=check, text=True, input=input,
                          capture_output=capture)


def sudo(*args, **kw):
    return run('sudo', '-n', *args, **kw)


def as_schoolnav(release, *args, env=None):
    env = dict(env or {})
    pairs = [f'{k}={v}' for k, v in env.items()]
    return sudo('-u', 'schoolnav', 'env', '-C', str(release), *pairs, str(release / '.venv/bin/python'), *args)


def ensure_account():
    if run('id', 'schoolnav', check=False, capture=True).returncode != 0:
        sudo('useradd', '--system', '--no-create-home', '--home-dir', '/nonexistent',
             '--shell', '/usr/sbin/nologin', '--user-group', 'schoolnav')


def lock_down(path):
    # root owns; group schoolnav reads; nobody else. `X` keeps execute bits only
    # where they already exist (venv interpreters, scripts) plus directories.
    sudo('chown', '-R', 'root:schoolnav', path)
    sudo('chmod', '-R', 'u=rwX,g=rX,o=', path)


def build_release(source, commit):
    release = OPT / 'releases' / commit
    sudo('mkdir', '-p', release.parent)
    sudo('rm', '-rf', release)
    sudo('rsync', '-a', '--delete', '--exclude', '.git', '--exclude', '__pycache__',
         '--exclude', 'tests/', f'{source}/', f'{release}/')
    sudo('python3', '-m', 'venv', release / '.venv')
    sudo(release / '.venv/bin/pip', 'install', '--disable-pip-version-check', '--no-cache-dir',
         '-r', release / 'backend/requirements.txt')
    lock_down(release)
    return release


def install_maps(src):
    sudo('mkdir', '-p', MAPS)
    sudo('rsync', '-a', '--delete', f'{src}/', f'{MAPS}/')
    lock_down(MAPS.parent)


def install_config(recipients):
    # 0755: the public age recipients file must be readable by schoolnav;
    # the secrets file inside stays root 0600 (systemd reads it as root).
    sudo('install', '-d', '-m', '0755', '-o', 'root', '-g', 'root', ETC)
    if run('sudo', '-n', 'test', '-f', ETC / 'upload.env', check=False).returncode != 0:
        # Same secrets as before; MAP_DATA_DIR now comes from the unit.
        text = sudo('cat', OLD_ENV, capture=True).stdout
        lines = [l for l in text.splitlines() if not l.startswith('MAP_DATA_DIR=')]
        sudo('install', '-m', '0600', '-o', 'root', '-g', 'root', '/dev/stdin', ETC / 'upload.env',
             input='\n'.join(lines) + '\n')
    if recipients:
        if run('which', 'age', check=False, capture=True).returncode != 0:
            raise SystemExit('install the `age` package first (apt install age)')
        sudo('install', '-m', '0644', '-o', 'root', '-g', 'root', recipients, ETC / 'backup-recipients.txt')
    backup_env = ('BACKUP_TARGET=dir:/var/backups/school-nav\n'
                  f'BACKUP_RECIPIENTS={ETC}/backup-recipients.txt\nBACKUP_RETENTION_DAYS=7\n')
    sudo('install', '-m', '0644', '-o', 'root', '-g', 'root', '/dev/stdin', ETC / 'backup.env', input=backup_env)
    sudo('install', '-d', '-m', '0700', '-o', 'schoolnav', '-g', 'schoolnav', BACKUPS)
    sudo('install', '-d', '-m', '0700', '-o', 'schoolnav', '-g', 'schoolnav', STATE, STATE / 'db')


def ensure_key(release):
    sudo('install', '-d', '-m', '0700', '-o', 'root', '-g', 'root', CREDS)
    existing = sudo('find', CREDS, '-maxdepth', '1', '-name', 'field-key-v*', capture=True).stdout.strip()
    if not existing:
        sudo(release / '.venv/bin/python', '-m', 'backend.manage', 'genkey', '1', CREDS)
        print('NEW FIELD KEY created at', CREDS / 'field-key-v1',
              '- copy it to offline storage now; it is not in any backup.')


def snapshot_units(stamp):
    keep = Path(f'/home/ubuntu/school-nav-upload/units-before-{stamp}')
    run('mkdir', '-p', keep)
    for name in UNITS:
        sudo('cp', '-a', f'/etc/systemd/system/{name}', keep, check=False)
    sudo('cp', '-a', OLD_DROPIN, keep / 'real.conf', check=False)
    current = run('readlink', OPT / 'current', check=False, capture=True).stdout.strip()
    return keep, current


def install_units(release):
    for name in UNITS:
        sudo('install', '-m', '0644', release / 'deploy' / name, f'/etc/systemd/system/{name}')
    sudo('rm', '-f', OLD_DROPIN)
    sudo('systemctl', 'daemon-reload')


def verify_access(release):
    """Prove the service account reads code, maps and keys via real systemd."""
    sudo('systemd-run', '--wait', '--pipe', '--quiet', '-p', 'User=schoolnav', '-p', 'Group=schoolnav',
         '-p', f'LoadCredential=school-nav-keys:{CREDS}', '-p', f'WorkingDirectory={release}',
         '-p', f'Environment=SCHOOL_NAV_DATABASE_URL={DB_URL}', '-p', 'ProtectHome=yes',
         release / '.venv/bin/python', '-m', 'backend.manage', 'check')
    sudo('-u', 'schoolnav', 'test', '-r', MAPS)
    sudo('-u', 'schoolnav', 'test', '-x', release / '.venv/bin/python')


def migrate(release, upload_user):
    env = dict(SCHOOL_NAV_DATABASE_URL=DB_URL, SCHOOL_NAV_STATE_DIR=STATE,
               BACKUP_TARGET='dir:/var/backups/school-nav', BACKUP_RECIPIENTS=ETC / 'backup-recipients.txt',
               UPLOAD_USER=upload_user)
    as_schoolnav(release, '-m', 'backend.manage', 'migrate', env=env)
    as_schoolnav(release, '-m', 'backend.manage', 'seed', env=env)


def health():
    env = dict(l.split('=', 1) for l in sudo('cat', ETC / 'upload.env', capture=True).stdout.splitlines()
               if '=' in l and not l.startswith('#'))
    req = urllib.request.Request('http://127.0.0.1:15051/api/health', headers={'X-Forwarded-Proto': 'https'})
    if env.get('REAL_UPLOADS') == '1':
        token = base64.b64encode(f"{env.get('UPLOAD_USER', 'raymond')}:{env['UPLOAD_PASSWORD']}".encode()).decode()
        req.add_header('Authorization', 'Basic ' + token)
    for _ in range(20):
        try:
            body = json.load(urllib.request.urlopen(req, timeout=3))
            if body.get('storage', {}).get('enabled'):
                return body
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError('health_check_failed')


def rollback(keep, previous):
    print('ROLLING BACK')
    for name in UNITS:
        if (keep / name).exists():
            sudo('install', '-m', '0644', keep / name, f'/etc/systemd/system/{name}', check=False)
        else:
            sudo('rm', '-f', f'/etc/systemd/system/{name}', check=False)
    if (keep / 'real.conf').exists():
        sudo('install', '-D', '-m', '0644', keep / 'real.conf', OLD_DROPIN, check=False)
    if previous:
        sudo('ln', '-sfn', previous, OPT / 'current', check=False)
    sudo('systemctl', 'daemon-reload', check=False)
    sudo('systemctl', 'restart', 'school-nav-upload', check=False)


def main():
    global DRY
    p = argparse.ArgumentParser()
    p.add_argument('--source', required=True, type=Path)
    p.add_argument('--commit', required=True)
    p.add_argument('--maps-from', required=True, type=Path)
    p.add_argument('--backup-recipients', type=Path)
    p.add_argument('--upload-user', default='raymond')
    p.add_argument('--dry-run', action='store_true')
    a = p.parse_args()
    DRY = a.dry_run
    if not all(c in '0123456789abcdef' for c in a.commit) or len(a.commit) < 7:
        sys.exit('commit must be a hex sha')
    stamp = datetime.datetime.now().strftime('%Y%m%d-%H%M%S')
    ensure_account()
    release = build_release(a.source, a.commit)
    install_maps(a.maps_from)
    install_config(a.backup_recipients)
    ensure_key(release)
    keep, previous = snapshot_units(stamp)
    try:
        install_units(release)
        migrate(release, a.upload_user)
        verify_access(release)
        sudo('ln', '-sfn', release, OPT / 'current')
        sudo('systemctl', 'restart', 'school-nav-upload')
        sudo('systemctl', 'enable', 'school-nav-recheck.service')
        sudo('systemctl', 'restart', 'school-nav-recheck.service')
        if not DRY:
            print(json.dumps(health().get('storage')))
        if a.backup_recipients:
            sudo('systemctl', 'enable', '--now', 'school-nav-backup.timer')
            sudo('systemctl', 'start', 'school-nav-backup.service')
        else:
            print('Backup timer NOT enabled: no --backup-recipients given.')
    except Exception:
        rollback(keep, previous)
        raise
    print('Installed', release, '- previous units saved in', keep)


if __name__ == '__main__':
    main()
