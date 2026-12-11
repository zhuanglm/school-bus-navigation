// Format lab: import a config, try two samples, record them, enable, retire (synthetic data only).
'use strict';
const assert=require('node:assert/strict');
const fs=require('node:fs');
const {chromium}=require('playwright');
const [base,yamlPath,pdfA,pdfB]=process.argv.slice(2);
(async()=>{
 const browser=await chromium.launch();const page=await browser.newPage({viewport:{width:1280,height:900}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 page.on('dialog',d=>d.accept());
 try{
  await page.goto(`${base}/formats`);
  await page.waitForSelector('.fmt-card h2');
  assert.match(await page.textContent('#formats'),/正在使用：内置配置/);
  await page.fill('#yaml',fs.readFileSync(yamlPath,'utf8'));
  await page.click('#import');
  await page.waitForSelector('#import-result.fmt-ok');
  assert.match(await page.textContent('#import-result'),/第 1 版（草稿）/);
  const row=page.locator('tr',{hasText:'第 1 版'});
  for(const pdf of [pdfA,pdfB]){
   await row.getByRole('button',{name:'试跑样本'}).click();
   await page.setInputFiles('#pdf',pdf);
   await page.click('#run-trial');
   await page.waitForSelector('.fmt-confirm');
   const out=await page.textContent('#trial-out');
   assert.match(out,/识别：本配置认得这个文件/);
   assert.match(out,/11 项交叉校验全部通过/);
   assert.doesNotMatch(out,/Example, Fictional|Sample, Person/);
   const record=page.getByRole('button',{name:'记录这份样本'});
   assert.equal(await record.isDisabled(),true);
   await page.check('#checked');
   await record.click();
   await page.waitForSelector('.fmt-confirm .fmt-ok');
  }
  if(process.env.SCREENSHOT_DIR)await page.screenshot({path:`${process.env.SCREENSHOT_DIR}/formats.png`,fullPage:true});
  await row.getByRole('button',{name:'启用'}).click();
  await page.waitForFunction(()=>/正在使用：导入的版本/.test(document.querySelector('#formats').textContent));
  assert.match(await row.textContent(),/已启用/);
  await row.getByRole('button',{name:'停用（恢复内置配置）'}).click();
  await page.waitForFunction(()=>/已停用/.test(document.querySelector('#formats').textContent));
  assert.deepEqual(errors,[]);
 }finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1);});
