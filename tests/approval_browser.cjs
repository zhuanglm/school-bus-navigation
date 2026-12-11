// Whole-route approval, revision draft and library card, driven by tests/test_saved_runs_browser.py.
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [base,version]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch();const page=await browser.newPage({viewport:{width:1400,height:1000}});
 const errors=[];page.on('pageerror',e=>{if(errors.length<20)errors.push(e.message);});
 try{
  await page.goto(`${base}/version?id=${version}`);await page.waitForSelector('.approval-items');
  assert.equal((await page.textContent('.approval-items')).match(/✓/g).length,5);
  await page.click('text=批准整条路线');await page.waitForFunction(()=>/已批准并冻结/.test(document.querySelector('#approval').textContent));
  assert.match(await page.textContent('#title'),/当前生效/);
  assert.equal(await page.isVisible('.review-panel'),false);  // frozen: no editing controls
  await page.click('text=编辑（建立修订草稿）');await page.waitForURL(u=>!u.href.endsWith(version));
  await page.waitForSelector('.review-panel');assert.match(await page.textContent('#title'),/草稿/);
  await page.goto(`${base}/library`);await page.waitForSelector('.run-card');
  const card=await page.textContent('.run-card');
  assert.match(card,/当前生效/);assert.match(card,/待确认修订/);assert.match(card,/查看路线/);assert.match(card,/继续审核/);
  if(process.env.SCREENSHOT_DIR)await page.screenshot({path:`${process.env.SCREENSHOT_DIR}/library-revision.png`,fullPage:true});
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
