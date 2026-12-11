// The route-check row says why a leg has no route and what the map has instead (synthetic data only).
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [base,version]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch();const page=await browser.newPage({viewport:{width:1280,height:900}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 try{
  await page.goto(`${base}/version?id=${version}`);await page.waitForSelector('.review-checks');
  const text=await page.textContent('.review-checks');
  assert.match(text,/1 → 2 · [^\n]*沿路书道路找不到连通的路线/);
  assert.match(text,/第 2 步 EXAMPLE RD：路书方向 SW，地图上从这里出发是 NE/);
  if(process.env.SCREENSHOT_DIR)await page.locator('.review-checks').screenshot({path:`${process.env.SCREENSHOT_DIR}/segment-reason.png`});
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
