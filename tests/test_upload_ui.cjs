// Exercise upload flow failures and recovery with synthetic responses only.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const vm=require('node:vm');
const path=require('node:path');
class Element{
 constructor(tag){this.tag=tag;this.children=[];this.attrs={};this.className='';this.hidden=false;this.disabled=false;this.textContent='';}
 append(...items){this.children.push(...items);}
 replaceChildren(...items){this.children=items;this._value=undefined;}
 setAttribute(k,v){this.attrs[k]=String(v);}
 get options(){return this.children.filter(c=>c.tag==='option');}
 set value(v){this._value=v;}
 get value(){if(this._value!==undefined)return this._value;return (this.options.find(o=>o.selected)||this.options[0])?.value||'';}
 get classList(){return {contains:name=>this.className.split(' ').includes(name)};}
}
const contextData={authorities:[{code:'OSTA',name:'Example Authority'}],operators:[{code:'VOYAGO',name:'Voyago',authorities:['OSTA']}]};
const response=(status,value)=>({status,ok:status>=200&&status<300,json:async()=>value});
const settled=()=>new Promise(resolve=>setImmediate(resolve));
function harness(fetcher){
 const elements={};for(const id of ['authority','operator','vehicle-body','wheelchair','language'])elements[id]=new Element('select');
 for(const id of ['form','status','submit','org-retry','org-select','authority-name','operator-name','results','summary','runs','details','logout','file'])elements[id]=new Element(id==='form'?'form':'div');
 elements.form.elements={authority:elements.authority,operator:elements.operator,vehicle_body_group:elements['vehicle-body'],wheelchair_accessible:elements.wheelchair};
 elements.file.files=[{name:'synthetic.pdf',size:9,bytes:Buffer.from('%PDF-test')}];elements['vehicle-body'].value='BIG_YELLOW';elements.wheelchair.value='false';
 class Form{constructor(){this.fields=new Map();}append(k,v){this.fields.set(k,v);}get(k){return this.fields.get(k);}}
 class Reader{
  constructor(){this.readyState=0;}
  readAsArrayBuffer(file){
   this.readyState=1;file.reads=(file.reads||0)+1;
   const unavailable=file.unavailable,bytes=file.bytes||Buffer.from('%PDF-test');
   queueMicrotask(()=>{if(this.readyState!==1)return;this.readyState=2;if(unavailable){this.onerror();return;}this.result=Uint8Array.from(bytes).buffer;this.onload();});
  }
  abort(){this.readyState=2;this.onabort();}
 }
 const sandbox={Blob,FileReader:Reader,console,crypto:require("node:crypto").webcrypto,document:{createElement:tag=>new Element(tag),querySelector:s=>elements[s.slice(1)],querySelectorAll:()=>[],documentElement:{}},window:{routeMap:()=>new Element('map'),routeStudentSummary:()=>new Element('student')},location:{href:''},fetch:fetcher,FormData:Form,setTimeout:fn=>queueMicrotask(fn)};
 vm.runInNewContext(fs.readFileSync(path.join(__dirname,'../backend/web/app.js'),'utf8'),sandbox);
 return {elements,sandbox};
}
(async()=>{
 let fail=true,submitted;
 const parsed={header:{route:'TEST',operator:'Voyago'},upload_context:{authority:contextData.authorities[0],operator:contextData.operators[0],operator_check:'match'},runs:[{run:'TEST.001',stops:[],steps:[],checks:{ok:true,issues:[],warnings:[]},vehicle:{body_group:'BIG_YELLOW',wheelchair_accessible:false,source:'upload_default'}}]};
 const h=harness(async(url,options)=>{
  if(url==='/school-nav/api/context')return response(fail?503:200,contextData);
  if(url==='/school-nav/api/uploads'){submitted=options.body;return response(202,{job_id:'test-job',job_token:'test-token'});}
  if(url.endsWith('/compare'))return response(200,{outcome:'NEW'});
  return response(200,{status:'needs_review',result:parsed});
 });
 await settled();assert(h.elements.submit.disabled);assert(!h.elements['org-retry'].hidden);assert(h.elements.status.textContent.includes('重试'));
 fail=false;await h.elements['org-retry'].onclick();assert(!h.elements.submit.disabled);assert(h.elements['org-retry'].hidden);
 await h.elements.form.onsubmit({preventDefault(){}});
 assert.equal(submitted.get('authority'),'OSTA');assert.equal(submitted.get('operator'),'VOYAGO');assert.equal(submitted.get('vehicle_body_group'),'BIG_YELLOW');assert.equal(submitted.get('wheelchair_accessible'),'false');
 assert.equal(h.elements.results.hidden,false);
 const all=root=>[root,...root.children.flatMap(all)];
 const runRow=all(h.elements.details).find(e=>e.className==='run-vehicle');
 const selectors=runRow.children.filter(e=>e.tag==='select');selectors[0].value='MINIBUS';selectors[0].onchange();
 assert.equal(parsed.runs[0].vehicle.body_group,'MINIBUS');assert.equal(parsed.runs[0].vehicle.source,'run_override');assert(all(runRow).some(e=>String(e.textContent).includes('尚未保存')));
 console.log('PASS: organization load failure is visible and retry recovers; upload carries vehicle/org choices; run override stays explicitly unsaved');
 const uploadRuns=JSON.parse(JSON.stringify(parsed));uploadRuns.runs=[0,1,2].map(i=>({...JSON.parse(JSON.stringify(parsed.runs[0])),run:'TEST.00'+i}));
 const calls=[];
 const auto=harness(async(url,options)=>{
  calls.push(url);
  if(url==='/school-nav/api/context')return response(200,contextData);
  if(url==='/school-nav/api/uploads')return response(202,{job_id:'auto-job',job_token:'auto-token'});
  if(url.endsWith('/runs/0/compare'))return response(200,{outcome:'NEW'});
  if(url.endsWith('/runs/1/compare'))return response(200,{outcome:'RESTORED',version_id:'existing',content_state:'DRAFT'});
  if(url.endsWith('/runs/2/compare'))return response(200,{outcome:'NEEDS_DECISION',differences:{active_version_no:1,baseline:'ACTIVE',baseline_version_id:'v1',header:[],stops:[],counts:{same:0,changed:1,added:0,removed:0}}});
  return response(200,{status:'needs_review',result:uploadRuns});
 });
 await settled();await auto.elements.form.onsubmit({preventDefault(){}});
 assert.equal(calls.filter(u=>u.endsWith('/compare')).length,3);
 assert.equal(calls.filter(u=>u.endsWith('/save')).length,0);
 assert.equal(uploadRuns.runs[0]._match,'NEW');assert.equal(uploadRuns.runs[1]._saved,'existing');assert.equal(uploadRuns.runs[2]._match,'changed');
 auto.elements.runs.children[2].onclick();assert(all(auto.elements.details).some(e=>e.className==='run-diff'));
 console.log('PASS: parsing automatically compares every Run and shows changes without a save click or a draft write');
 const expiredContext=harness(async()=>response(401,{error:'authentication_required'}));await settled();assert.equal(expiredContext.sandbox.location.href,'/school-nav/login');
 const expiredPoll=harness(async url=>url==='/school-nav/api/context'?response(200,contextData):url==='/school-nav/api/uploads'?response(202,{job_id:'test-job',job_token:'test-token'}):response(401,{error:'authentication_required'}));
 await settled();await expiredPoll.elements.form.onsubmit({preventDefault(){}});assert.equal(expiredPoll.sandbox.location.href,'/school-nav/login');
 console.log('PASS: expired sessions redirect at both context loading and job polling');
 // A cloud handle is readable only during the file-selection event, not when the user later submits.
 let cloudBody,uploads=0;
 const cloud=harness(async(url,options)=>{
  if(url==='/school-nav/api/context')return response(200,contextData);
  if(url==='/school-nav/api/uploads'){uploads++;cloudBody=options.body;return response(503,{error:'queue_full'});}
  throw new Error('unexpected request');
 });
 await settled();const providerFile=cloud.elements.file.files[0];
 cloud.elements.file.onchange();assert.equal(providerFile.reads,1,'cloud read must start synchronously on change');
 providerFile.unavailable=true; // provider handle expires before submit
 await settled();await cloud.elements.form.onsubmit({preventDefault(){}});
 assert.equal(uploads,1);assert.notEqual(cloudBody.get('file'),providerFile);
 assert.equal(await cloudBody.get('file').text(),'%PDF-test');
 await cloud.elements.form.onsubmit({preventDefault(){}});assert.equal(uploads,2);assert.equal(providerFile.reads,1,'retry reuses captured bytes');
 const bad={name:'cloud.pdf',size:9,unavailable:true};cloud.elements.file.files=[bad];cloud.elements.file.onchange();await settled();
 await cloud.elements.form.onsubmit({preventDefault(){}});assert.equal(uploads,2);
 assert(cloud.elements.status.textContent.includes('无法读取'));assert(cloud.elements.status.textContent.includes('下载'));assert.equal(cloud.elements.file.disabled,false);
 const empty={name:'empty.pdf',size:0,bytes:Buffer.alloc(0)};cloud.elements.file.files=[empty];cloud.elements.file.onchange();await settled();
 await cloud.elements.form.onsubmit({preventDefault(){}});assert.equal(uploads,2);assert(cloud.elements.status.textContent.includes('无法读取'));
 const stale={name:'stale.pdf',size:1,bytes:Buffer.alloc(5*1024*1024+1)};cloud.elements.file.files=[stale];cloud.elements.file.onchange();await settled();
 await cloud.elements.form.onsubmit({preventDefault(){}});assert.equal(uploads,2);assert(cloud.elements.status.textContent.includes('5 MB'));
 console.log('PASS: cloud file read starts on selection, uploads captured bytes after handle expires, retries reuse bytes, and unreadable/empty/oversized reads never upload');

})().catch(error=>{console.error(error);process.exitCode=1;});
