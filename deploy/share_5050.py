"""Move the existing app behind Nginx and share the already-public port 5050.

Run over SSH as ubuntu. No firewall changes. Configuration backups and rollback
are local to the server. The existing app source/data are not modified.
"""
import datetime
import pathlib
import subprocess
import time
import urllib.request

def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)

def sudo_write(path, body):
    run('sudo','-n','tee',str(path),input=body,stdout=subprocess.DEVNULL)

def health(url):
    last = None
    for attempt in range(25):
        try:
            with urllib.request.urlopen(url, timeout=5) as response:
                if response.status==200:
                    return
        except Exception as exc:
            last=exc
        time.sleep(.4)
    raise RuntimeError(f'Health check failed: {url}: {last}')

override_dir=pathlib.Path('/etc/systemd/system/shuttle-web.service.d')
override=override_dir/'school-nav-proxy.conf'
site=pathlib.Path('/etc/nginx/sites-enabled/school-nav-5050.conf')
default=pathlib.Path('/etc/nginx/sites-available/default')
targets=[override,site,default]
originals={p:p.read_bytes() if p.exists() else None for p in targets}
stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup=pathlib.Path('/home/ubuntu/school-nav/deploy/backups')/stamp
backup.mkdir(parents=True,mode=0o700)
for p,body in originals.items():
    if body is not None:
        (backup/p.name).write_bytes(body)

service='''[Service]
ExecStart=
ExecStart=/home/ubuntu/shuttle-web/.venv/bin/gunicorn --workers 1 --threads 4 --timeout 180 --bind 127.0.0.1:15050 wsgi:app
'''
nginx='''# Shared public port; app sources and data remain independent.
server {
    listen 5050 default_server;
    server_name _;
    client_max_body_size 20m;
    location = /school-nav { return 301 /school-nav/; }
    location /school-nav/ {
        alias /var/www/school-nav/;
        index index.html;
        autoindex off;
        add_header X-Content-Type-Options nosniff always;
        add_header Referrer-Policy no-referrer always;
    }
    location / {
        proxy_pass http://127.0.0.1:15050;
        proxy_set_header Host $http_host;
        proxy_set_header X-Real-IP $remote_addr;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_read_timeout 180s;
        proxy_send_timeout 180s;
    }
}
'''
health('http://127.0.0.1:5050/')
try:
    run('sudo','-n','mkdir','-p',str(override_dir))
    sudo_write(override,service.encode())
    sudo_write(site,nginx.encode())
    # Retire only the school-nav port-80 include installed in the previous turn.
    body=originals[default].replace(b'\tinclude /etc/nginx/snippets/school-nav.conf;\n',b'')
    sudo_write(default,body)
    run('sudo','-n','nginx','-t')
    run('sudo','-n','systemctl','daemon-reload')
    run('sudo','-n','systemctl','restart','shuttle-web')
    health('http://127.0.0.1:15050/')
    run('sudo','-n','systemctl','reload','nginx')
    health('http://127.0.0.1:5050/school-nav/')
    health('http://127.0.0.1:5050/')
    health('http://127.0.0.1:5050/driver')
    health('http://127.0.0.1:5050/school-nav/route.json')
except Exception:
    for p,body in originals.items():
        if body is None:
            run('sudo','-n','unlink',str(p))
        else:
            sudo_write(p,body)
    run('sudo','-n','nginx','-t')
    run('sudo','-n','systemctl','reload','nginx')
    # Allow old nginx workers to release the port before restoring Gunicorn.
    time.sleep(1)
    run('sudo','-n','systemctl','daemon-reload')
    run('sudo','-n','systemctl','restart','shuttle-web')
    raise
print('PASS: shuttle home, driver page, school-nav page and route JSON return 200.')
print('Public: http://<server-host>:5050/school-nav/')
print('Internal app: 127.0.0.1:15050 (not public)')
print('Backups:',backup)
