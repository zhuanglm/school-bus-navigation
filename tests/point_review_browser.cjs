// Browser flow for exception-only point review, driven by tests/test_saved_runs_browser.py with synthetic data only.
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [base,version]=process.argv.slice(2);
const small=page=>page.$$eval('.review-panel button,.review-panel select,.review-panel input,.review-panel textarea',els=>els.filter(e=>e.offsetParent&&e.getBoundingClientRect().height<44&&e.type!=='radio').map(e=>e.outerHTML.slice(0,80)));
(async()=>{
 const browser=await chromium.launch();const page=await browser.newPage({viewport:{width:1400,height:1000}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 try{
  await page.goto(`${base}/version?id=${version}`);await page.waitForSelector('.review-panel');
  // The automatic check runs after saving: the single-candidate stop is normal and folded away, never confirmed.
  for(let i=0;i<60&&!/自动核对正常/.test(await page.textContent('.review-panel'));i++){await page.waitForTimeout(500);await page.reload();await page.waitForSelector('.review-panel');}
  assert.match(await page.textContent('.review-normal summary'),/正常站点（1）/);
  assert.match(await page.textContent('.review-normal'),/1\..*自动核对正常/);
  // The stop with two candidates is listed first and says why it needs a person.
  assert.match(await page.textContent('.review-panel > .review-points .review-point >> nth=0'),/2\..*需要处理/);
  await page.click('.review-panel > .review-points .review-point >> nth=0');
  // Two panes: scrolling the review content to the bottom leaves the map in view.
  await page.$eval('#review',el=>{el.scrollTop=el.scrollHeight;});await page.evaluate(()=>window.scrollTo(0,document.body.scrollHeight));
  const panes=await page.evaluate(()=>{const m=document.querySelector('#map svg').getBoundingClientRect(),r=document.querySelector('#review');return {mapTop:m.top,mapBottom:m.bottom,inner:getComputedStyle(r).overflowY,scrolls:r.scrollHeight>r.clientHeight,scrolled:r.scrollTop};});
  assert.equal(panes.inner,'auto');assert.ok(panes.mapTop>=0&&panes.mapBottom<=1000,JSON.stringify(panes));
  if(panes.scrolls)assert.ok(panes.scrolled>0,JSON.stringify(panes));
  await page.$eval('#review',el=>{el.scrollTop=0;});
  assert.match(await page.textContent('.review-why'),/有 2 个路书候选位置/);
  // Choosing one of the listed candidates needs no written note.
  await page.click('.review-candidate input >> nth=0');
  await page.click('text=确认这个候选位置');await page.waitForSelector('.review-ok');
  assert.match(await page.textContent('.review-normal'),/2\..*人工已确认/);
  // The worker checks the segment; the page shows the result for the current input.
  await page.waitForFunction(()=>/1 → 2 · 通过/.test(document.querySelector('.review-checks').textContent),null,{timeout:30000});
  // Moving a stop far from its candidates is confirmed without any note; the outcome shows beside the buttons.
  assert.equal(await page.getAttribute('.review-normal','open'),'');  // the selected stop's group stays open
  await page.click('text=调整停靠位置');await page.click('text=在地图上点选或拖动');
  const box=await page.locator('#map svg').boundingBox();await page.mouse.click(box.x+box.width*0.6,box.y+box.height*0.45);
  await page.waitForSelector('.review-marker.draft');
  const lat=Number(await page.inputValue('.review-manual input >> nth=0'));assert.ok(Number.isFinite(lat));
  await page.fill('.review-manual input >> nth=0',String(lat+0.001));await page.press('.review-manual input >> nth=0','Tab');  // about 110 m away
  await page.click('text=确认调整后的位置');await page.waitForSelector('.review-detail .review-ok');
  const shown=await page.$eval('.review-detail .review-ok',el=>{const r=el.getBoundingClientRect();return r.top>=0&&r.bottom<=window.innerHeight;});
  assert.ok(shown,'the outcome of a confirmation is visible next to the buttons');
  assert.equal(await page.$('.review-panel .error'),null);
  assert.match(await page.textContent('.review-normal'),/2\..*人工已确认/);
  if(process.env.SCREENSHOT_DIR)await page.screenshot({path:`${process.env.SCREENSHOT_DIR}/point-review.png`,fullPage:true});
  assert.deepEqual(await small(page),[]);
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
