from pathlib import Path
import subprocess

def write(path,text): subprocess.run(['sudo','-n','tee',path],input=text.encode(),stdout=subprocess.DEVNULL,check=True)
main=Path('/etc/nginx/nginx.conf');original=main.read_text()
if 'stream {\n' not in original:
    Path('/home/ubuntu/school-nav-upload/nginx.before-tls-multiplex').write_text(original)
    write(str(main),original+'''\nstream {
    map $ssl_preread_protocol $school_backend {
        "" 127.0.0.1:15052;
        default 127.0.0.1:5051;
    }
    server {
        listen 5050;
        ssl_preread on;
        proxy_pass $school_backend;
        proxy_connect_timeout 5s;
        proxy_timeout 180s;
    }
}
''')
site=Path('/etc/nginx/sites-enabled/school-nav-5050.conf')
s=site.read_text().replace('listen 5050 default_server;', 'listen 127.0.0.1:15052 default_server;').replace('https://151.145.39.156:5051','https://151.145.39.156:5050')
write(str(site),s)
site=Path('/etc/nginx/sites-enabled/school-nav-secure.conf')
write(str(site),site.read_text().replace('listen 5051 ssl;', 'listen 127.0.0.1:5051 ssl;'))
subprocess.run(['sudo','-n','nginx','-t'],check=True)
# Restart releases the old HTTP listener before the stream listener claims it.
subprocess.run(['sudo','-n','systemctl','restart','nginx'],check=True)
subprocess.run(['sudo','-n','iptables','-D','INPUT','-p','tcp','--dport','5051','-m','conntrack','--ctstate','NEW','-j','ACCEPT'],check=True)
subprocess.run(['sudo','-n','netfilter-persistent','save'],check=True)
print('5050 serves HTTP and HTTPS; TLS upload backend remains loopback-only')
