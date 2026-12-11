from pathlib import Path
import subprocess,secrets,hashlib,time,urllib.request,ssl,base64,json

def run(*args,**kwargs): return subprocess.run(args,check=True,**kwargs)
root=Path('/home/ubuntu/school-nav-upload')
run('tar','-xzf','/tmp/school-nav-real.tar.gz','-C',str(root))
secret=Path('/home/ubuntu/.school-nav-upload.env')
if not secret.exists():
    password=secrets.token_urlsafe(24)
    secret.write_text('REAL_UPLOADS=1\nUPLOAD_USER=raymond\nUPLOAD_PASSWORD='+password+'\n')
    secret.chmod(0o600)
password=dict(line.split('=',1) for line in secret.read_text().splitlines())['UPLOAD_PASSWORD']
run('sudo','-n','mkdir','-p','/etc/systemd/system/school-nav-upload.service.d','/etc/nginx/school-nav-tls')
run('sudo','-n','tee','/etc/systemd/system/school-nav-upload.service.d/real.conf',input=b'[Service]\nEnvironmentFile=/home/ubuntu/.school-nav-upload.env\n',stdout=subprocess.DEVNULL)
cert='/etc/nginx/school-nav-tls/cert.pem';key='/etc/nginx/school-nav-tls/key.pem'
if subprocess.run(['sudo','-n','test','-f',cert]).returncode:
    run('sudo','-n','openssl','req','-x509','-newkey','rsa:2048','-nodes','-days','90','-keyout',key,'-out',cert,'-subj','/CN=151.145.39.156','-addext','subjectAltName=IP:151.145.39.156',stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    run('sudo','-n','chmod','600',key)
config = """server {
 listen 5051 ssl;
 server_name 151.145.39.156;
 ssl_certificate /etc/nginx/school-nav-tls/cert.pem;
 ssl_certificate_key /etc/nginx/school-nav-tls/key.pem;
 ssl_protocols TLSv1.2 TLSv1.3;
 client_max_body_size 6m;
 location = / { return 302 /school-nav/upload/; }
 location = /school-nav/upload { return 302 /school-nav/upload/; }
 location /school-nav/upload/ {
   proxy_pass http://127.0.0.1:15051/;
   proxy_set_header X-Forwarded-Proto https;
   proxy_set_header Host $http_host;
 }
 location /school-nav/api/ {
   proxy_pass http://127.0.0.1:15051/api/;
   proxy_set_header X-Forwarded-Proto https;
   proxy_set_header Host $http_host;
   proxy_read_timeout 45s;
 }
 location / { return 404; }
}
"""
run('sudo','-n','tee','/etc/nginx/sites-enabled/school-nav-secure.conf',input=config.encode(),stdout=subprocess.DEVNULL)
# Retire the plaintext preview routes; the shuttle and old map remain unchanged.
site=Path('/etc/nginx/sites-enabled/school-nav-5050.conf')
s=site.read_text()
a=s.index('    # Synthetic-only PDF'); b=s.index('    location /school-nav/ {',a)
s=s[:a]+"    location = /school-nav/upload { return 302 https://151.145.39.156:5051/school-nav/upload/; }\n    location /school-nav/upload/ { return 302 https://151.145.39.156:5051$request_uri; }\n    location /school-nav/api/ { return 403; }\n"+s[b:]
run('sudo','-n','tee',str(site),input=s.encode(),stdout=subprocess.DEVNULL)
run('sudo','-n','nginx','-t')
run('sudo','-n','systemctl','daemon-reload')
run('sudo','-n','systemctl','restart','school-nav-upload')
run('sudo','-n','systemctl','reload','nginx')
# Open only the previously authorized 5051 port if a host firewall is active.
ufw=subprocess.run(['sudo','-n','ufw','status'],capture_output=True,text=True)
if 'Status: active' in ufw.stdout: run('sudo','-n','ufw','allow','5051/tcp')
certbytes=subprocess.check_output(['sudo','-n','cat',cert])
print('CERT_SHA256='+hashlib.sha256(ssl.PEM_cert_to_DER_cert(certbytes.decode())).hexdigest())
print('UPLOAD_USER=raymond')
print('UPLOAD_PASSWORD='+password)
