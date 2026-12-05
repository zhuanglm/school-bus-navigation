"""Oracle synthetic preview installer; invoked via SSH stdin, no firewall changes."""
from pathlib import Path
import datetime
import subprocess
import time
import urllib.request


def run(*args,**kwargs):
    return subprocess.run(args,check=True,**kwargs)


project=Path('/home/ubuntu/school-nav-upload')
project.mkdir(mode=0o700,exist_ok=True)
run('tar','-xzf','/tmp/school-nav-upload.tar.gz','-C',str(project))
if not (project/'.venv/bin/python').exists():
    run('python3','-m','venv',str(project/'.venv'))
run(str(project/'.venv/bin/pip'),'install','--disable-pip-version-check','-r',str(project/'backend/requirements.txt'))
run('sudo','-n','mkdir','-p','/var/www/school-nav-upload')
for name in ['index.html','app.js','style.css']:
    run('sudo','-n','install','-m','644',str(project/'backend/web'/name),'/var/www/school-nav-upload/'+name)
service=Path('/etc/systemd/system/school-nav-upload.service')
run('sudo','-n','install','-m','644',str(project/'deploy/school-nav-upload.service'),str(service))
run('sudo','-n','systemctl','daemon-reload')
run('sudo','-n','systemctl','enable','--now','school-nav-upload')
run('sudo','-n','systemctl','restart','school-nav-upload')

def wait(url):
    for attempt in range(30):
        try:
            with urllib.request.urlopen(url,timeout=3) as response:
                if response.status==200:
                    return
        except Exception:
            time.sleep(.3)
    raise RuntimeError('Preview health check failed')

wait('http://127.0.0.1:15051/api/health')
site=Path('/etc/nginx/sites-enabled/school-nav-5050.conf')
original=site.read_bytes()
backup=str(site)+'.before-upload-'+datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
# Keep backup OUTSIDE sites-enabled, which loads every file in that directory.
backup='/home/ubuntu/school-nav-upload/'+Path(backup).name
Path(backup).write_bytes(original)
locations='''    # Synthetic-only PDF upload preview; no real-student uploads.
    location = /school-nav/upload { return 301 /school-nav/upload/; }
    location /school-nav/upload/ {
        alias /var/www/school-nav-upload/;
        index index.html;
        autoindex off;
        add_header X-Content-Type-Options nosniff always;
    }
    location /school-nav/api/ {
        client_max_body_size 6m;
        proxy_pass http://127.0.0.1:15051/api/;
        proxy_set_header Host $http_host;
        proxy_read_timeout 45s;
    }
'''
if b'location /school-nav/api/' not in original:
    anchor=b'    location /school-nav/ {'
    if original.count(anchor)!=1:
        raise RuntimeError('Unexpected Nginx configuration')
    updated=original.replace(anchor,locations.encode()+anchor,1)
    run('sudo','-n','tee',str(site),input=updated,stdout=subprocess.DEVNULL)
    try:
        run('sudo','-n','nginx','-t')
        run('sudo','-n','systemctl','reload','nginx')
    except Exception:
        run('sudo','-n','tee',str(site),input=original,stdout=subprocess.DEVNULL)
        run('sudo','-n','nginx','-t')
        raise
for path in ['/','/driver','/school-nav/','/school-nav/upload/','/school-nav/api/health']:
    wait('http://127.0.0.1:5050'+path)
print('PASS: upload preview, health, original prototype and shuttle routes return 200')
