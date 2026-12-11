"""Activate an existing Certbot lineage without touching the shared 443 service."""
from pathlib import Path
import datetime
import subprocess
import ssl
import socket
import http.client
import time

DOMAIN='zlm-oracle.duckdns.org'
LINEAGE=Path('/etc/letsencrypt/live/school-nav-zlm-oracle')
SECURE=Path('/etc/nginx/sites-enabled/school-nav-secure.conf')
SHARED=Path('/etc/nginx/sites-enabled/school-nav-5050.conf')


def write(path,data):
    subprocess.run(['sudo','-n','tee',str(path)],input=data,stdout=subprocess.DEVNULL,check=True)


def main():
    subprocess.run(['sudo','-n','test','-s',str(LINEAGE/'fullchain.pem')],check=True)
    stamp=datetime.datetime.now(datetime.timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    backup=Path('/home/ubuntu/school-nav-upload')/('https-backup-'+stamp)
    backup.mkdir(mode=0o700)
    original={path:path.read_bytes() for path in [SECURE,SHARED]}
    for path,data in original.items():(backup/path.name).write_bytes(data)
    secure=original[SECURE].decode().replace('server_name 151.145.39.156;',f'server_name {DOMAIN};')
    secure=secure.replace('/etc/nginx/school-nav-tls/cert.pem',str(LINEAGE/'fullchain.pem')).replace('/etc/nginx/school-nav-tls/key.pem',str(LINEAGE/'privkey.pem'))
    shared=original[SHARED].decode().replace('https://151.145.39.156:5050',f'https://{DOMAIN}:5050')
    try:
        write(SECURE,secure.encode());write(SHARED,shared.encode())
        subprocess.run(['sudo','-n','nginx','-t'],check=True)
        subprocess.run(['sudo','-n','systemctl','reload','nginx'],check=True)
        # Oracle public-IP hairpin traffic may be blocked. Connect over loopback
        # while still verifying the domain's certificate against the normal CA store.
        for attempt in range(20):
            try:
                with socket.create_connection(('127.0.0.1',5050),timeout=5) as connection:
                    with ssl.create_default_context().wrap_socket(connection,server_hostname=DOMAIN) as tls:
                        tls.sendall(('GET /school-nav/upload/login HTTP/1.1\r\nHost: '+DOMAIN+':5050\r\nConnection: close\r\n\r\n').encode())
                        response=http.client.HTTPResponse(tls);response.begin()
                        if response.status!=200 or b'current-password' not in response.read():raise RuntimeError('Login verification failed')
                break
            except (OSError,RuntimeError):
                if attempt==19:raise
                time.sleep(.25)
    except Exception:
        for path,data in original.items():write(path,data)
        subprocess.run(['sudo','-n','nginx','-t'],check=True)
        subprocess.run(['sudo','-n','systemctl','reload','nginx'],check=True)
        raise
    hook=Path('/etc/letsencrypt/renewal-hooks/deploy/school-nav-nginx')
    subprocess.run(['sudo','-n','mkdir','-p',str(hook.parent)],check=True)
    write(hook,b'#!/bin/sh\nset -eu\n/usr/sbin/nginx -t\n/bin/systemctl reload nginx\n')
    subprocess.run(['sudo','-n','chmod','755',str(hook)],check=True)
    subprocess.run(['sudo','-n','systemctl','enable','--now','certbot.timer'],check=True)
    print('Trusted HTTPS active: https://'+DOMAIN+':5050/school-nav/upload/')
    print('Renewal timer and Nginx deploy hook enabled; no firewall or 443 changes')


if __name__=='__main__':main()
