// Browser flow for an upload that updates a route in use (PRD 6.3), synthetic data only.
// The first save answer is replaced by a NEEDS_DECISION fixture; the choice then goes to the real server.
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [base,pdf]=process.argv.slice(2);
const summary=(total,jk)=>({total,met_at_bus:{JK:jk,SK:0,OTHER:0}});
const fixture={outcome:'NEEDS_DECISION',version_id:null,differences:{active_version_id:'v1',baseline:'ACTIVE',baseline_version_id:'v1',active_version_no:1,header:[{field:'h_riders',old:'1',new:'2'}],counts:{same:1,changed:1,added:1,removed:0},
 stops:[{status:'same',changes:[],old:{seq:1,name:'MAIN AT FIRST',time:'7:00 AM',students:summary(0,0)},new:{seq:1,name:'MAIN AT FIRST',time:'7:00 AM',students:summary(0,0)}},
        {status:'changed',changes:['time','students'],old:{seq:2,name:'MAIN AT SECOND',time:'7:05 AM',students:summary(1,1)},new:{seq:2,name:'MAIN AT SECOND',time:'7:09 AM',students:summary(2,2)}},
        {status:'added',changes:[],old:null,new:{seq:3,name:'MAIN AT THIRD',time:'7:12 AM',students:summary(0,0)}}]}};
(async()=>{
 const browser=await chromium.launch();const page=await browser.newPage({viewport:{width:1280,height:900}});
 const errors=[],decisions=[];page.on('pageerror',e=>errors.push(e.message));
 let first=true;
 await page.route('**/runs/*/save',async route=>{const body=JSON.parse(route.request().postData()||'{}');decisions.push([body.decision??null,body.baseline_version_id??null]);
  if(first){first=false;await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(fixture)});return;}
  await route.continue();});
 try{
  await page.goto(`${base}/`);await page.waitForSelector('#authority option',{state:'attached'});
  await page.setInputFiles('#file',pdf);await page.click('#submit');
  await page.waitForSelector('.run-save button',{timeout:20000});
  await page.click('.run-save button');await page.waitForSelector('.run-diff');
  if(process.env.SCREENSHOT_DIR)await page.locator('.run-diff').screenshot({path:`${process.env.SCREENSHOT_DIR}/update-diff.png`});
  const text=await page.textContent('.run-diff');
  assert.match(text,/这条路线已在使用（第 1 版）/);assert.match(text,/相同 1 · 有变化 1 · 新增 1 · 删除 0/);
  assert.match(text,/7:05 AM.*7:09 AM/s);assert.match(text,/时间、学生人数/);assert.match(text,/2 人（需接车 JK 2 · SK 0）/);assert.match(text,/学生人数: 1 → 2/);
  assert.equal(await page.$$eval('.run-diff tr.diff-added',r=>r.length),1);
  // The choice names the baseline shown. The real server has no version 'v1', so the baseline changed:
  // nothing is created and the page asks for a fresh save instead of acting on an unseen baseline.
  await page.click('text=用上传版本更新（建立更新草稿）');await page.waitForSelector('text=比较对象已不存在');
  assert.equal(await page.$$('.run-save a').then(a=>a.length),0);
  await page.click('.run-save button');await page.waitForSelector('.run-save a');
  assert.deepEqual(decisions,[[null,null],['UPDATE','v1'],[null,null]]);
  // An identical approved version is reused: the link opens it as approved, not as stops to confirm.
  const reuse=await browser.newPage({viewport:{width:1280,height:900}});reuse.on('pageerror',e=>errors.push(e.message));
  await reuse.route('**/runs/*/save',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({outcome:'REUSED_FROZEN',version_id:'v1',content_state:'FROZEN',lifecycle_state:'ACTIVE'})}));
  await reuse.goto(`${base}/`);await reuse.waitForSelector('#authority option',{state:'attached'});
  await reuse.setInputFiles('#file',pdf);await reuse.click('#submit');await reuse.waitForSelector('.run-save button',{timeout:20000});
  await reuse.click('.run-save button');await reuse.waitForSelector('.run-save a');
  assert.equal((await reuse.textContent('.run-save a')).trim(),'打开已批准的路线');
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
