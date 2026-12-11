'use strict';
const fs=require('node:fs'),vm=require('node:vm'),assert=require('node:assert/strict');
const password={type:'password'},button={attrs:{},addEventListener(_,fn){this.click=fn;},setAttribute(k,v){this.attrs[k]=v;}};
vm.runInNewContext(fs.readFileSync(require('node:path').join(__dirname,'../backend/web/login.js'),'utf8'),{document:{querySelector:s=>s==='#password'?password:button}});
button.click();assert.equal(password.type,'text');assert.equal(button.attrs['aria-pressed'],'true');
button.click();assert.equal(password.type,'password');assert.equal(button.attrs['aria-pressed'],'false');
console.log('PASS: password visibility toggles without form submission');
