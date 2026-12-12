// Browser flow for the route page's automatic-check status (synthetic data only).
// Driven by tests/test_check_status_browser.py in phases: save, stale, unqueued, error.
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [base,phase,pdfOrId]=process.argv.slice(2);
const reviewText=page=>page.textContent('#review');
(async()=>{
 const browser=await chromium.launch();const page=await browser.newPage({viewport:{width:1280,height:900}});
 const errors=[],posts=[];page.on('pageerror',e=>errors.push(e.message));
 page.on('request',r=>{if(r.method()==='POST'&&r.url().endsWith('/recheck'))posts.push(r.url());});
 try{
  if(phase==='save'){
   await page.goto(`${base}/upload/desktop`);await page.waitForSelector('#authority option',{state:'attached'});
   await page.setInputFiles('#file',pdfOrId);await page.click('#submit');
   await page.waitForSelector('.run-save button',{timeout:20000});await page.click('.run-save button');await page.waitForSelector('.run-save a');
   console.log('VERSION',new URL(await page.getAttribute('.run-save a','href'),base).searchParams.get('id'));
  }
  const url=`${base}/version?id=${pdfOrId}`;
  if(phase==='stale'){
   // The page is read just before the check writes its results: the first read still says "not checked".
   let first=true;
   await page.route(`**/api/versions/${pdfOrId}`,async route=>{const res=await route.fetch();const body=await res.json();
    if(first){first=false;for(const s of body.run.stops)if(s.review)s.review.state='NOT_CHECKED';for(const s of body.run.map.segments)s.check_state='NOT_CHECKED';}
    await route.fulfill({response:res,json:body});});
   await page.goto(url);
   await page.waitForFunction(()=>/检查失败/.test(document.querySelector('#review')?.textContent||''),null,{timeout:20000});
   const text=await reviewText(page);
   assert.ok(!/尚未核对|正在自动核对|未检查/.test(text),'the finished results replace the early read: '+text.slice(0,300));
   assert.equal(posts.length,0,'a finished check is read, not queued again');
  }
  if(phase==='unqueued'){
   // Nothing checked and nothing queued: the page starts the check itself and shows it running.
   await page.goto(url);
   await page.waitForFunction(()=>/检查失败/.test(document.querySelector('#review')?.textContent||''),null,{timeout:30000});
   assert.equal(posts.length,1,'one check was queued by the page');
   assert.match(await page.textContent('#check-progress'),/路线检查完成/);
  }
  if(phase==='error'){
   await page.route('**/checks',route=>route.fulfill({status:500,contentType:'application/json',body:'{"error":"boom"}'}));
   await page.goto(url);await page.waitForSelector('#check-progress.error');
   assert.match(await page.textContent('#check-progress'),/无法读取核对进度/);
   await page.unroute('**/checks');await page.click('#check-progress button');
   await page.waitForFunction(()=>!document.querySelector('#check-progress.error'));
  }
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
