// Browser flow for point review, driven by tests/test_saved_runs_browser.py with synthetic data only.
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
  // Candidate chosen in the panel, then confirmed explicitly.
  await page.click('.review-point >> nth=0');await page.click('.review-candidate input >> nth=0');
  await page.click('text=确认并保存此点');await page.waitForSelector('.review-ok');
  assert.match(await page.textContent('.review-point >> nth=0'),/已确认/);
  // Two candidates: choosing one needs a written basis.
  await page.click('.review-point >> nth=1');await page.click('.review-candidate input >> nth=0');
  await page.click('text=确认并保存此点');await page.waitForSelector('.review-panel .error');
  assert.match(await page.textContent('.review-panel .error'),/依据/);
  await page.fill('.review-detail textarea','Matches the route-book distance from stop 1');
  await page.click('text=确认并保存此点');await page.waitForSelector('.review-ok');
  assert.match(await page.textContent('.review-point >> nth=1'),/已确认/);
  // The worker checks the segment; the page shows the result for the current input.
  await page.waitForFunction(()=>/1 → 2 · 通过/.test(document.querySelector('.review-checks').textContent),null,{timeout:30000});
  // Manual placement on the map, saved as a draft (not confirmed).
  await page.click('.review-point >> nth=1');await page.click('text=在地图上点选或拖动');
  const box=await page.locator('#map svg').boundingBox();await page.mouse.click(box.x+box.width*0.6,box.y+box.height*0.45);
  await page.waitForSelector('.review-marker.draft');
  assert.notEqual(await page.inputValue('.review-manual input >> nth=0'),'');
  await page.fill('.review-detail textarea','Curb side moved after site visit');
  await page.click('text=保存草稿（不确认）');await page.waitForSelector('.review-ok');
  assert.match(await page.textContent('.review-point >> nth=1'),/已选未确认/);
  if(process.env.SCREENSHOT_DIR)await page.screenshot({path:`${process.env.SCREENSHOT_DIR}/point-review.png`,fullPage:true});
  assert.deepEqual(await small(page),[]);
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
