// Mobile upload → parse result → compare (docs/UI-DESIGN.md), phone viewport, synthetic data only.
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs'),path=require('node:path');
const {chromium}=require('playwright');
const [base,pdf]=process.argv.slice(2);
const shots=process.env.SCREENSHOT_DIR;
// Full-page screenshots: sticky bars are drawn once (top and bottom) instead of over the middle of the capture.
const shot=async(page,name)=>{if(!shots)return;const bars=on=>page.evaluate(on=>document.querySelectorAll('.appbar,.bottom-nav').forEach(n=>n.style.position=on?'static':''),on);
 await bars(true);await page.screenshot({path:path.join(shots,name),fullPage:true});await bars(false);};
const summary=(total,jk)=>({total,met_at_bus:{JK:jk,SK:0,OTHER:0}});
const fixture={outcome:'NEEDS_DECISION',version_id:null,differences:{baseline:'ACTIVE',baseline_version_id:'v1',active_version_no:1,header:[{field:'h_riders',old:'1',new:'2'}],counts:{same:1,changed:1,added:1,removed:0},
 stops:[{status:'same',changes:[],old:{seq:1,name:'MAIN AT FIRST',time:'7:00 AM',students:summary(0,0)},new:{seq:1,name:'MAIN AT FIRST',time:'7:00 AM',students:summary(0,0)}},
        {status:'changed',changes:['time','students'],old:{seq:2,name:'MAIN AT SECOND',time:'7:05 AM',students:summary(1,1)},new:{seq:2,name:'MAIN AT SECOND',time:'7:09 AM',students:summary(2,2)}},
        {status:'added',changes:[],old:null,new:{seq:3,name:'MAIN AT THIRD',time:'7:12 AM',students:summary(0,0)}}]}};
// A phone user agent: /upload and /runs serve the mobile pages to phones (desktop pages otherwise).
const PHONE={userAgent:'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1',viewport:{width:390,height:844},deviceScaleFactor:shots?2:1,hasTouch:true,isMobile:true};
(async()=>{
 const browser=await chromium.launch();const errors=[];
 const open=async()=>{const p=await browser.newPage(PHONE);p.on('pageerror',e=>errors.push(e.message));return p;};
 try{
  const page=await open();
  // Organisations fail to load once: the retry button is visible and works.
  let contextFails=1;await page.route('**/api/context',route=>contextFails-->0?route.fulfill({status:500,body:'{}'}):route.continue());
  await page.goto(`${base}/upload`);await page.waitForSelector('#org-retry',{state:'visible'});
  assert.ok(await page.isVisible('#org-card'));assert.match(await page.textContent('#status'),/无法加载运输局和公司/);
  await page.click('#org-retry');await page.waitForSelector('#authority option',{state:'attached'});
  await page.waitForFunction(()=>document.querySelector('#org-card').hidden&&!document.querySelector('#submit').disabled);await page.unroute('**/api/context');
  assert.equal(await page.getAttribute('.bottom-nav a[aria-current="page"]','href'),'/school-nav/upload');
  assert.ok(await page.isChecked('input[name="vehicle_body_group"][value="BIG_YELLOW"]'));
  await page.waitForFunction(()=>{const i=[...document.querySelectorAll('.vehicle-chips img')];return i.length===3&&i.every(x=>x.complete&&x.naturalWidth>0);});
  await shot(page,'1-upload-form.png');

  // Not a PDF: a clear failure, the vehicle choice is kept, retry is offered.
  const notPdf=path.join(path.dirname(pdf),'not-a-pdf.pdf');fs.writeFileSync(notPdf,'hello');
  await page.click('label.chip:has(input[value="MINIBUS"])');
  await page.setInputFiles('#file',notPdf);assert.equal((await page.textContent('#file-name')).trim(),'not-a-pdf.pdf');
  await page.click('#submit');await page.waitForSelector('#failure:not([hidden])');
  assert.equal((await page.textContent('#state .on')).trim(),'出错');
  assert.equal((await page.textContent('#failure-title')).trim(),'无法解析这份 PDF');
  assert.equal((await page.textContent('#failure-text')).trim(),'请选择 PDF 文件。');
  assert.match(await page.textContent('#failure-kept'),/Minibus/);assert.ok(await page.isVisible('#retry'));
  await shot(page,'2-upload-error.png');

  // The real sample: every Run gets a card; student names never reach the page.
  await page.click('label.chip:has(input[value="BIG_YELLOW"])');
  await page.setInputFiles('#file',pdf);await page.click('#submit');
  await page.waitForSelector('#progress:not([hidden])');assert.equal((await page.textContent('#state .on')).trim(),'解析中');
  await page.waitForSelector('.upload-run[data-state="new"]',{timeout:30000});
  await page.waitForFunction(()=>!document.querySelector('.upload-run[data-state="checking"]'));
  const runs=await page.$$eval('.upload-run',c=>c.length);assert.ok(runs>=2,'the sample has several runs');
  assert.match(await page.textContent('#result-title'),new RegExp(`拆出 ${runs} 个 Run`));
  assert.match(await page.textContent('#unsaved-note'),new RegExp(`还有 ${runs} 个 Run 尚未保存`));
  const body=await page.textContent('body');
  for(const name of ['Example, Fictional','Sample, Person','Another, Example'])assert.ok(!body.includes(name),`no student name: ${name}`);
  assert.match(body,/需接车 JK/);
  await page.click('.upload-run >> nth=0 >> summary');await shot(page,'3-parse-results.png');

  // Second Run: vehicle changed in the preview only. First Run: save, open, come back.
  await page.selectOption('.upload-run >> nth=1 >> .run-vehicle select >> nth=0','MINIBUS');
  await page.click('.upload-run >> nth=0 >> text=保存为草稿');
  await page.waitForSelector('.upload-run[data-state="saved"] a');
  assert.match(await page.textContent('.upload-run >> nth=0'),/已保存为草稿/);
  const href=await page.getAttribute('.upload-run >> nth=0 >> a','href');assert.match(href,/from=upload/);
  await page.click('.upload-run >> nth=0 >> a');await page.waitForURL(/\/version\?/);await page.waitForSelector('#back');
  assert.equal((await page.textContent('#back')).trim(),'← 返回本次上传');assert.equal(await page.getAttribute('#back','href'),'/school-nav/upload?ui=mobile');
  await page.click('#back');await page.waitForSelector('.upload-run[data-state="saved"]',{timeout:20000});
  await page.waitForFunction(()=>!document.querySelector('.upload-run[data-state="checking"]'));
  assert.equal(await page.$$eval('.upload-run',c=>c.length),runs,'all runs of the upload are back');
  assert.equal(await page.getAttribute('.upload-run >> nth=1','data-state'),'new');
  assert.equal(await page.inputValue('.upload-run >> nth=1 >> .run-vehicle select >> nth=0'),'MINIBUS','the preview-only vehicle change is kept');

  // Leaving with unsaved Runs asks first; staying keeps the results.
  await page.click('.bottom-nav a >> nth=0');await page.waitForSelector('#leave[open]');
  assert.match(await page.textContent('#leave-text'),new RegExp(`有 ${runs-1} 个 Run 还没保存`));
  await shot(page,'5-leave-warning.png');
  await page.click('#leave-stay');assert.ok(!(await page.$('#leave[open]')));assert.match(page.url(),/\/upload(\?ui=mobile)?$/);

  // My routes: grouped by route, the save is announced, the unsaved upload links back.
  await page.goto(`${base}/runs`);await page.waitForSelector('.route-group');
  assert.match(await page.textContent('#flash'),/SYN\.001 已保存为草稿/);
  assert.match(await page.textContent('#upload-banner'),/还有 Run 未保存/);
  assert.equal(await page.$$eval('.route-group',g=>g.length),1);
  assert.match(await page.textContent('.group-head'),/线路 V00/);assert.match(await page.textContent('.group-head'),/1 个 Run/);
  assert.equal(await page.getAttribute('.group-head img.vehicle-icon','alt'),'Big Yellow','the vehicle is an icon with a label');
  assert.ok(await page.$eval('.group-head img.vehicle-icon',i=>i.complete&&i.naturalWidth>0),'the icon loads');
  assert.equal(await page.getAttribute('.group-head','aria-expanded'),'true','a single route opens by itself');
  assert.match(await page.textContent('.run-card'),/SYN\.001/);assert.doesNotMatch(await page.textContent('.run-card'),/线路 V00|Big Yellow/,'no repeated route or vehicle in the Run card');
  await shot(page,'6-my-routes.png');
  await page.click('.group-head');assert.equal(await page.getAttribute('.group-head','aria-expanded'),'false');assert.ok(await page.isHidden('.run-card'));
  await page.click('.group-head');
  // English labels (language chips on My routes; the upload page follows).
  await page.click('#language button[data-lang="en"]');assert.match(await page.textContent('.group-head'),/Route V00/);
  await page.click('#upload-banner');await page.waitForSelector('.upload-run[data-state="saved"]');
  assert.match(await page.textContent('#result-title'),/runs found/);
  await page.evaluate(()=>localStorage.setItem('school-nav-lang','zh'));await page.reload();await page.waitForSelector('.upload-run[data-state="saved"]');
  await page.waitForFunction(()=>!document.querySelector('.upload-run[data-state="checking"]'));

  // An update of a route in use: the differences, then keep or update (fixture for the first comparison only).
  // The second Run was never saved above, so on the real server it has no baseline at all.
  const diff=await open();const decisions=[];let first=true;
  await diff.route('**/runs/1/compare',async route=>{if(first){first=false;await route.fulfill({status:200,contentType:'application/json',body:JSON.stringify(fixture)});return;}await route.continue();});
  await diff.route('**/runs/1/save',async route=>{const b=JSON.parse(route.request().postData()||'{}');decisions.push([b.decision??null,b.baseline_version_id??null]);await route.continue();});
  await diff.goto(`${base}/upload`);await diff.waitForSelector('#authority option',{state:'attached'});
  await diff.evaluate(()=>sessionStorage.clear());
  await diff.setInputFiles('#file',pdf);await diff.click('#submit');
  await diff.waitForSelector('.run-diff',{timeout:30000});
  const text=await diff.textContent('.run-diff');
  assert.match(text,/与正在使用的第 1 版相比/);assert.match(text,/1 有变化/);assert.match(text,/1 新增/);
  assert.match(text,/时间: 7:05 AM → 7:09 AM/);assert.match(text,/学生人数: 1 人 → 2 人/);assert.match(text,/学生人数: 1 → 2/);
  assert.equal(await diff.$$eval('.diff-stops > li.diff-added',r=>r.length),1);
  assert.equal(await diff.$$eval('.diff-stops > li',r=>r.length),2,'unchanged stops are not listed');
  assert.match(await diff.textContent('#unsaved-note'),new RegExp(`还有 ${runs-1} 个 Run 尚未保存`),'a Run already saved with the same content is not counted');
  await diff.locator('.run-diff').scrollIntoViewIfNeeded();await shot(diff,'4-compare-versions.png');
  // The real server has no version 'v1': nothing is created and the page asks for a fresh save.
  await diff.click('text=用上传版本更新');await diff.waitForSelector('text=比较对象已不存在');
  assert.equal(await diff.locator('.upload-run >> nth=1 >> a').count(),0);
  await diff.click('.upload-run >> nth=1 >> text=保存为草稿');await diff.waitForSelector('.upload-run >> nth=1 >> a');
  assert.deepEqual(decisions,[['UPDATE','v1'],[null,null]]);
  await diff.close();

  // Parsing progress shows the real stage: Runs found, then map matching (job status held for the check).
  const slow=await open();
  await slow.route(/\/api\/jobs\/[^/]+$/,route=>route.request().method()==='GET'?route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({status:'mapping',runs_found:['SYN.001','SYN.101'],result:null})}):route.continue());
  await slow.goto(`${base}/upload`);await slow.waitForSelector('#authority option',{state:'attached'});await slow.evaluate(()=>sessionStorage.clear());
  // Until the upload has a job id there is nothing to come back to: no way to leave yet.
  let releaseUpload;const uploadHeld=new Promise(r=>releaseUpload=r);
  await slow.route('**/api/uploads',async route=>{await uploadHeld;await route.continue();});
  await slow.setInputFiles('#file',pdf);await slow.click('#submit');await slow.waitForSelector('#progress:not([hidden])');
  assert.ok(await slow.isHidden('#progress-leave'),'no leave button before the job exists');
  releaseUpload();await slow.waitForFunction(()=>document.querySelector('#stage-badge')?.textContent==='地图匹配');
  assert.ok(await slow.isVisible('#progress-leave'));
  const stages=await slow.textContent('#stages');assert.match(stages,/已拆分 2 个 Run（SYN\.001, SYN\.101）/);assert.match(stages,/正在核对站点坐标和道路/);
  assert.equal((await slow.textContent('#progress-leave')).trim(),'返回线路列表');
  await shot(slow,'2b-parsing.png');
  await slow.click('#progress-leave');await slow.waitForSelector('#upload-banner:not([hidden])');assert.match(await slow.textContent('#upload-banner'),/正在后台解析/);assert.match(await slow.textContent('#upload-banner'),/继续本次上传/);
  await slow.unroute(/\/api\/jobs\/[^/]+$/);
  await slow.evaluate(()=>{const u=JSON.parse(sessionStorage.getItem('school-nav-upload'));u.id='gone';sessionStorage.setItem('school-nav-upload',JSON.stringify(u));});
  await slow.reload();await slow.waitForFunction(()=>/结果已过期/.test(document.querySelector('#upload-banner').textContent));
  await slow.close();
  // Map preview: folded until opened, then the read-only route map (synthetic map added to the parse result).
  const mapPage=await open();
  await mapPage.route(/\/api\/jobs\/[^/]+$/,async route=>{if(route.request().method()!=='GET')return route.continue();const res=await route.fetch();const body=await res.json();
   if(body.result?.runs){const r=body.result.runs[0];r.stops.forEach((st,i)=>st.map={coordinates:[-75.70+i*0.004,45.40+i*0.002]});
    r.map={located_stops:r.stops.length,total_stops:r.stops.length,context:[],segments:[{coordinates:r.stops.map(st=>st.map.coordinates)}]};}
   await route.fulfill({response:res,json:body});});
  await mapPage.goto(`${base}/upload`);await mapPage.waitForSelector('#authority option',{state:'attached'});await mapPage.evaluate(()=>sessionStorage.clear());
  await mapPage.setInputFiles('#file',pdf);await mapPage.click('#submit');await mapPage.waitForSelector('.upload-run .map-preview',{timeout:30000});
  assert.equal(await mapPage.$$eval('.map-preview',d=>d.length),1,'only Runs with a map get a preview');
  assert.ok(!(await mapPage.$('.map-preview .route-map')),'not drawn until opened');
  await mapPage.click('.map-preview summary');await mapPage.waitForSelector('.map-preview .map-frame svg');
  assert.match(await mapPage.textContent('.map-preview'),/已定位: 2\/2/);
  await mapPage.locator('.map-preview').scrollIntoViewIfNeeded();await shot(mapPage,'7-map-preview.png');
  await mapPage.close();
  // An identical approved version: open it as approved, nothing to save.
  const same=await open();
  await same.route('**/runs/*/compare',route=>route.fulfill({status:200,contentType:'application/json',body:JSON.stringify({outcome:'REUSED_FROZEN',version_id:'v1',content_state:'FROZEN',lifecycle_state:'ACTIVE'})}));
  await same.goto(`${base}/upload`);await same.waitForSelector('#authority option',{state:'attached'});await same.evaluate(()=>sessionStorage.clear());
  await same.setInputFiles('#file',pdf);await same.click('#submit');await same.waitForSelector('.upload-run[data-state="frozen"] a',{timeout:30000});
  assert.equal((await same.textContent('.upload-run >> nth=0 >> a')).trim(),'打开已批准的路线');
  assert.match(await same.textContent('#unsaved-note'),/都已处理/);
  await same.close();

  // An expired upload says so once and is cleared.
  await page.evaluate(()=>{const u=JSON.parse(sessionStorage.getItem('school-nav-upload'));u.created-=31*60*1000;sessionStorage.setItem('school-nav-upload',JSON.stringify(u));});
  await page.goto(`${base}/runs`);await page.waitForSelector('#upload-banner:not([hidden])');
  assert.match(await page.textContent('#upload-banner'),/结果已过期，请重新上传/);
  await page.goto(`${base}/upload`);await page.waitForFunction(()=>/已过期/.test(document.querySelector('#status').textContent));
  assert.ok(await page.isHidden('#results'));assert.ok(await page.isVisible('#form'));
  assert.equal(await page.evaluate(()=>sessionStorage.getItem('school-nav-upload')),null);

  // The desktop preview is still there.
  await page.goto(`${base}/upload/desktop`);await page.waitForSelector('#runs',{state:'attached'});
  assert.deepEqual(errors,[]);
  console.log('Mobile upload flow passed');
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
