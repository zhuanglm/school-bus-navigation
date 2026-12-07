// Browser flow for saved Runs, driven by tests/test_saved_runs_browser.py with synthetic data only.
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [base,pdf]=process.argv.slice(2);
const small=page=>page.$$eval('button,a,select,input',els=>els.filter(e=>e.offsetParent&&!e.closest('.map-frame')&&!(e.href||'').includes('openstreetmap')&&e.getBoundingClientRect().height<44).map(e=>e.outerHTML.slice(0,80)));
(async()=>{
 const browser=await chromium.launch();const page=await browser.newPage({viewport:{width:1280,height:900}});
 const errors=[],studentCalls=[];page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.url().includes('/students'))studentCalls.push(r.url());});
 try{
  await page.goto(`${base}/library`);await page.waitForSelector('#empty:not([hidden])');
  assert.match(await page.textContent('#empty-title'),/还没有/);
  await page.goto(`${base}/`);await page.waitForSelector('#authority option',{state:'attached'});
  await page.setInputFiles('#file',pdf);await page.click('#submit');
  await page.waitForSelector('.run-save button',{timeout:20000});
  await page.click('.run-save button');await page.waitForSelector('.run-save a');
  await page.click('#library-link');await page.waitForSelector('.run-card');
  assert.equal((await page.$$('.run-card')).length,1);
  const library=await page.textContent('body');assert.ok(!library.includes('Fictional'),'library must not show student names');
  assert.deepEqual(await small(page),[]);
  await page.click('.run-card a.primary');await page.waitForSelector('#map svg');
  assert.equal(studentCalls.length,0,'students are not fetched until a stop is opened');
  await page.click('#map button.unlocated');await page.waitForFunction(()=>document.querySelector('.map-popup').textContent.includes('Fictional'));
  assert.equal(studentCalls.length,1);
  await page.selectOption('#vehicle-body','MINIBUS');await page.click('#vehicle-save');
  await page.waitForFunction(()=>/第 2 次修订.*重新运行/.test(document.querySelector('#vehicle-msg').textContent));
  assert.deepEqual(await small(page),[]);
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
