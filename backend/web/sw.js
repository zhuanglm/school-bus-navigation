'use strict';
// School Bus Navigation service worker. Scope: /school-nav/.
// Only the public app shell (styles, icons, offline page) is cached. Pages and /api/ responses can hold
// route and student data, so they always go to the network and are never stored here.
const CACHE_PREFIX='school-nav-shell-';
const VERSION=CACHE_PREFIX+'20261212-2';
const SHELL=['/school-nav/assets/offline.html','/school-nav/assets/mobile.css?v=20261212-upload-1',
 '/school-nav/assets/icon-192.png','/school-nav/assets/icon-512.png','/school-nav/assets/icon-180.png','/school-nav/assets/icon-32.png',
 '/school-nav/assets/vehicle-big-yellow.svg','/school-nav/assets/vehicle-minivan.svg','/school-nav/assets/vehicle-minibus.svg'];
self.addEventListener('install',event=>{event.waitUntil(caches.open(VERSION).then(c=>c.addAll(SHELL)).then(()=>self.skipWaiting()));});
self.addEventListener('activate',event=>{event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(k=>k.startsWith(CACHE_PREFIX)&&k!==VERSION).map(k=>caches.delete(k)))).then(()=>self.clients.claim()));});
self.addEventListener('fetch',event=>{
 const req=event.request,url=new URL(req.url);
 if(req.method!=='GET'||url.origin!==self.location.origin)return;
 if(req.mode==='navigate'){
  // Network only; when offline show the offline page instead of the browser's error.
  event.respondWith(fetch(req).catch(()=>caches.match('/school-nav/assets/offline.html')));
  return;
 }
 if(SHELL.includes(url.pathname+url.search)){
  event.respondWith(caches.match(req).then(hit=>hit||fetch(req)));
 }
});
