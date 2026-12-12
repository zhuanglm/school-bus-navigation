// Browser flow: open a saved route from an upload, come back, and find the same upload (synthetic data only).
// Driven by tests/test_upload_return_browser.py; base is the server's /school-nav root.
'use strict';
const assert=require('node:assert/strict');
const {chromium}=require('playwright');
const [base,pdf]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch();const page=await browser.newPage({viewport:{width:1280,height:900}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 try{
  await page.goto(`${base}/upload/desktop`);await page.waitForSelector('#authority option',{state:'attached'});
  await page.setInputFiles('#file',pdf);await page.click('#submit');
  await page.waitForSelector('.run-save button',{timeout:20000});
  const runs=await page.$$eval('#runs button',b=>b.length);assert.ok(runs>=2,'the sample has several runs');
  // Change the vehicle of the second Run in the preview only, then save the first Run.
  await page.click('#runs button >> nth=1');await page.selectOption('.run-context select >> nth=0','MINIBUS');
  await page.click('#runs button >> nth=0');await page.click('.run-save button');await page.waitForSelector('.run-save a');
  const href=await page.getAttribute('.run-save a','href');assert.match(href,/from=upload/);
  await page.click('.run-save a');await page.waitForSelector('#map svg');
  assert.equal((await page.textContent('#back')).trim(),'← 返回本次上传');
  // Language switch keeps the right label.
  await page.selectOption('#language','en');assert.equal((await page.textContent('#back')).trim(),'← Back to this upload');await page.selectOption('#language','zh');
  await page.click('#back');await page.waitForSelector('.run-save a',{timeout:20000});
  assert.equal(await page.$$eval('#runs button',b=>b.length),runs,'all runs of the upload are back');
  assert.match(await page.textContent('#runs button >> nth=0'),/已保存草稿/);
  await page.click('#runs button >> nth=1');await page.waitForSelector('.run-save button');
  assert.match(await page.textContent('#runs button >> nth=1'),/尚未保存/);
  assert.equal(await page.inputValue('.run-context select >> nth=0'),'MINIBUS','the preview-only vehicle change is kept');
  // Browser back also returns to the upload.
  await page.click('#runs button >> nth=0');await page.click('.run-save a');await page.waitForSelector('#map svg');
  await page.goBack();await page.waitForSelector('#runs button');
  assert.equal(await page.$$eval('#runs button',b=>b.length),runs);
  // Opened any other way, the route page offers only the library.
  const id=new URL(href,base).searchParams.get('id');
  await page.goto(`${base}/version?id=${id}`);await page.waitForSelector('#map svg');
  assert.equal((await page.textContent('#back')).trim(),'← 已保存 Run');assert.match(await page.getAttribute('#back','href'),/\/runs$/);
  const other=await browser.newPage();await other.goto(`${base}${href.replace('/school-nav','')}`);await other.waitForSelector('#map svg');
  assert.equal((await other.textContent('#back')).trim(),'← 已保存 Run','a copied link in another tab has no upload to return to');await other.close();
  // An expired record says so once and is cleared.
  await page.goto(`${base}/upload/desktop`);await page.waitForSelector('#runs button');
  await page.evaluate(()=>{const u=JSON.parse(sessionStorage.getItem('school-nav-upload'));u.created-=31*60*1000;sessionStorage.setItem('school-nav-upload',JSON.stringify(u));});
  await page.goto(`${base}/version?id=${id}&from=upload`);await page.waitForSelector('#map svg');
  assert.equal((await page.textContent('#back')).trim(),'← 已保存 Run','no way back to an expired upload');
  await page.goto(`${base}/upload/desktop`);await page.waitForFunction(()=>/结果已过期/.test(document.querySelector('#status').textContent));
  assert.ok(await page.isHidden('#results'));
  assert.equal(await page.evaluate(()=>sessionStorage.getItem('school-nav-upload')),null);
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
