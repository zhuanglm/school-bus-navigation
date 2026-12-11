#!/usr/bin/python3
"""Certbot DNS-01 hook. Credentials stay root-only on the deployment host."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import urllib.parse
import urllib.request

CREDENTIALS=Path('/etc/letsencrypt/duckdns-school-nav.json')


def main():
    mode=sys.argv[1]
    credentials=json.loads(CREDENTIALS.read_text())
    domain=os.environ.get('CERTBOT_DOMAIN','')
    validation=os.environ.get('CERTBOT_VALIDATION','')
    if domain!=credentials['domain'] or not domain.endswith('.duckdns.org') or not validation:
        raise RuntimeError('Unexpected domain or missing validation')
    params=dict(domains=domain.removesuffix('.duckdns.org'),token=credentials['token'],txt=validation)
    if mode=='cleanup':params['clear']='true'
    elif mode!='auth':raise RuntimeError('Unknown hook action')
    url='https://www.duckdns.org/update?'+urllib.parse.urlencode(params)
    # Never print exceptions containing the credential-bearing URL.
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url,headers={'User-Agent':'SchoolNavigation-Certbot/1.0'}),timeout=25) as response:
                if response.read(100).strip()!=b'OK':raise RuntimeError('DNS update rejected')
            break
        except Exception:
            if attempt==2:raise RuntimeError('DuckDNS update failed') from None
            time.sleep(3)
    if mode=='cleanup':
        print('DNS proof cleaned up');return
    name='_acme-challenge.'+domain
    for attempt in range(24):
        visible=True
        for resolver in ['1.1.1.1','8.8.8.8']:
            query=subprocess.run(['dig','+time=3','+tries=1','+short','TXT',name,'@'+resolver],capture_output=True,text=True)
            if query.returncode or validation not in query.stdout:visible=False
        if visible:
            print('DNS proof visible to public resolvers');return
        if attempt%3==0:print('Waiting for DNS proof propagation',flush=True)
        time.sleep(10)
    raise RuntimeError('DNS proof propagation timed out')


if __name__=='__main__':
    try:main()
    except Exception as error:
        # No traceback, URL, credential, or remote response is exposed.
        print('DNS hook failed: '+str(error) if isinstance(error,RuntimeError) else 'DNS hook failed',file=sys.stderr)
        sys.exit(1)
