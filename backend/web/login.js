'use strict';
const toggle=document.querySelector('#toggle-password'),password=document.querySelector('#password');
if(toggle&&password)toggle.addEventListener('click',()=>{const visible=password.type==='password';password.type=visible?'text':'password';toggle.textContent=visible?'隐藏密码':'显示密码';toggle.setAttribute('aria-pressed',String(visible));});
