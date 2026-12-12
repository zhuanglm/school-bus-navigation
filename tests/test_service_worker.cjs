'use strict';
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const handlers={},deleted=[],writes=[];
const current=fs.readFileSync('backend/web/sw.js','utf8').match(/CACHE_PREFIX\+'([^']+)'/)[1];
const context={URL, self:{location:{origin:'https://example.test'},addEventListener:(event,fn)=>handlers[event]=fn,clients:{claim:async()=>{}},skipWaiting:async()=>{}},
 caches:{keys:async()=>['school-nav-shell-old','school-nav-shell-'+current,'shuttle-cache'],delete:async key=>{deleted.push(key);},open:async name=>({addAll:async urls=>writes.push(...urls)}),match:async()=>({offline:true})},fetch:async req=>({network:req.url})};
vm.runInNewContext(fs.readFileSync('backend/web/sw.js','utf8'),context);
(async()=>{
 let pending;handlers.activate({waitUntil:p=>pending=p});await pending;
 assert.deepEqual(deleted,['school-nav-shell-old']);
 handlers.install({waitUntil:p=>pending=p});await pending;
 assert(writes.length>0);assert(!writes.some(url=>url.includes('/api/')||url.includes('/runs')||url.includes('/version')));
 let response;handlers.fetch({request:{method:'GET',mode:'cors',url:'https://example.test/school-nav/api/library'},respondWith:p=>response=p});
 assert.equal(response,undefined,'API must not be intercepted or cached');
 handlers.fetch({request:{method:'GET',mode:'navigate',url:'https://example.test/school-nav/runs'},respondWith:p=>response=p});
 assert.equal((await response).network,'https://example.test/school-nav/runs');
 console.log('Service worker: own-cache cleanup and network-only private data passed');
})().catch(e=>{console.error(e);process.exit(1)});
