'use strict';
// Sign-in and first-time setup pages: password toggle (admin only) and interface language.
// Server-side error messages stay in the language the server sent.
const toggle=document.querySelector('#toggle-password'),password=document.querySelector('#password');
const SHOW={zh:['显示密码','隐藏密码'],en:['Show','Hide'],fr:['Afficher','Masquer']};
let current='zh';
if(toggle&&password)toggle.addEventListener('click',()=>{const visible=password.type==='password';password.type=visible?'text':'password';toggle.textContent=(SHOW[current]||SHOW.zh)[visible?1:0];toggle.setAttribute('aria-pressed',String(visible));});
const WORDS={
 zh:{brand:'校车导航',tagline:'司机线路核对与出车准备',step1:'Google 登录',step2:'首次设置',signin_title:'使用 Google 登录',signin_text:'任何 Google 账号都可以登录，第一次登录即注册。以后请一直使用同一个 Google 账号，你的线路和草稿才会关联在一起。',google_button:'使用 Google 继续',google_unavailable:'Google 登录暂不可用，请稍后再试或联系平台管理员。',admin_login:'管理员登录',username:'用户名',password:'密码',admin_submit:'管理员登录',session_note:'登录后 7 天内有效，之后需要重新登录。',inapp_note:'若在微信等应用内打开，请在菜单中选择“在浏览器中打开”。',setup_title:'选择你的运输局和公司',verified:'已通过 Google 验证',company_label:'运输局 · 公司',choose:'请选择',access_note:'加入公司不等于能看到公司的全部线路。只有上传了对应路书的 Run 才会出现在你的线路里。',confirm:'确认并进入我的线路',wrong_org:'选错了请联系平台管理员调整。邮箱只用于显示和联系，不用于登录识别。'},
 en:{brand:'School Bus Navigation',tagline:'Route checks and pre-trip prep for drivers',step1:'Google sign-in',step2:'First-time setup',signin_title:'Sign in with Google',signin_text:'Any Google account works, and your first sign-in creates your account. Keep using the same Google account so your routes and drafts stay linked.',google_button:'Continue with Google',google_unavailable:'Google sign-in is not available right now. Try again later or contact your platform administrator.',admin_login:'Administrator sign-in',username:'Username',password:'Password',admin_submit:'Sign in as administrator',session_note:'You stay signed in for 7 days.',inapp_note:'If this opened inside another app, choose “Open in browser” from its menu.',setup_title:'Choose your transit authority and carrier',verified:'Verified with Google',company_label:'Transit authority · Carrier',choose:'Choose…',access_note:'Joining a carrier does not show you all of its routes. Only Runs from route sheets you upload appear in your list.',confirm:'Confirm and open my routes',wrong_org:'Picked the wrong one? Ask your platform administrator to change it. Your email is only shown for contact, not used to sign in.'},
 fr:{brand:'Navigation scolaire',tagline:'Vérification des trajets et préparation avant départ',step1:'Connexion Google',step2:'Première configuration',signin_title:'Se connecter avec Google',signin_text:'Tout compte Google fonctionne; la première connexion crée votre compte. Utilisez toujours le même compte Google pour garder vos trajets et brouillons.',google_button:'Continuer avec Google',google_unavailable:'La connexion Google n’est pas disponible pour le moment. Réessayez plus tard ou contactez l’administrateur de la plateforme.',admin_login:'Connexion administrateur',username:'Nom d’utilisateur',password:'Mot de passe',admin_submit:'Connexion administrateur',session_note:'Vous restez connecté pendant 7 jours.',inapp_note:'Si la page s’est ouverte dans une autre application, choisissez « Ouvrir dans le navigateur ».',setup_title:'Choisissez votre autorité de transport et votre transporteur',verified:'Vérifié avec Google',company_label:'Autorité de transport · Transporteur',choose:'Choisir…',access_note:'Rejoindre un transporteur ne donne pas accès à tous ses trajets. Seuls les Runs des documents que vous téléversez apparaissent dans votre liste.',confirm:'Confirmer et ouvrir mes trajets',wrong_org:'Mauvais choix? Demandez à l’administrateur de la plateforme de le corriger. Votre courriel sert seulement au contact, pas à la connexion.'}
};
function apply(lang){
 const W=WORDS[lang]||WORDS.zh;current=WORDS[lang]?lang:'zh';
 document.documentElement.lang=current==='zh'?'zh-CN':current;
 for(const e of document.querySelectorAll('[data-i18n]'))if(W[e.dataset.i18n])e.textContent=W[e.dataset.i18n];
 for(const b of document.querySelectorAll('[data-lang]'))b.setAttribute('aria-pressed',String(b.dataset.lang===current));
 if(toggle&&password)toggle.textContent=(SHOW[current]||SHOW.zh)[password.type==='password'?0:1];
}
if(document.querySelectorAll){
 for(const b of document.querySelectorAll('[data-lang]'))b.addEventListener('click',()=>{try{localStorage.setItem('school-nav-lang',b.dataset.lang);}catch(e){}apply(b.dataset.lang);});
 let saved='zh';try{saved=localStorage.getItem('school-nav-lang')||'zh';}catch(e){}
 if(saved!=='zh')apply(saved);
}
