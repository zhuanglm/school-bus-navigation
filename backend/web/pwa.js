'use strict';
// Registers the service worker (only on HTTPS or localhost; the browser enforces this anyway).
if('serviceWorker' in navigator&&(location.protocol==='https:'||location.hostname==='localhost'||location.hostname==='127.0.0.1')){
 window.addEventListener('load',()=>{navigator.serviceWorker.register('/school-nav/sw.js',{scope:'/school-nav/'}).catch(()=>{});});
}
// Keep the install prompt so the Account sheet can offer "Install app" on Android/Chrome.
window.addEventListener('beforeinstallprompt',e=>{e.preventDefault();window.schoolNavInstall=e;document.dispatchEvent(new Event('school-nav-installable'));});
