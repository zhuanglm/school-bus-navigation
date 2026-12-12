'use strict';
// Saved Run library: real data from /api/library only. No student data is requested or shown here.
const words={
 zh:{edit:'编辑',archived:n=>`第 ${n} 版已被新上传替代（历史）`,revision:n=>`待确认修订 第 ${n} 版`,review_n:n=>`继续审核第 ${n} 版 →`,view_future:n=>`查看未生效第 ${n} 版`,brand:'校车导航',title:'我的路线',description:'每个 Run 独立保存，打开即可查看或继续审核。',total:'可访问行程',active:'当前生效',draft:'待我确认',future:'尚未生效',all:'全部可访问',school:'学校',sort:'排序',recent:'最近保存',code:'Run 编号',clear:'清除筛选',search:'搜索 Run、学校或主线路…',all_schools:'全部学校',runs:n=>`${n} 个 Run`,stops:n=>`${n} 个路点`,confirmed:(a,b)=>`${a}/${b} 点无需处理`,issues:n=>`${n} 个待处理问题`,route:'主线路',saved:'最近保存',view:'查看路线 →',review:'继续审核 →',effective:d=>`计划 ${d} 生效 · 需人工启用`,all_confirmed:'全部路点已确认',loading:'正在加载…',failed:'无法加载路线列表，请刷新重试。',storage:'服务器尚未启用保存功能。',empty_title:'还没有已保存的 Run',no_match:'没有找到对应行程',no_match_text:'试试其他 Run 编号，或清除筛选条件。',year:y=>`${y} 学年 · 我的工作台`,shift:{AM:'早班',PM:'晚班',UNKNOWN:'班次未知'},body:{BIG_YELLOW:'Big Yellow',MINIBUS:'Minibus',MINIVAN:'Minivan',UNKNOWN:'车型待确认'},upload:'上传路书',nav_routes:'线路',nav_upload:'上传',nav_account:'我的',account:'我的',close:'关闭',signed_in_as:'登录账号',organization:'运输局 · 公司',school_year:'学年',org_note:'更改运输局或公司请联系平台管理员。',install:'安装到主屏幕',ios_install:'在 Safari 中点“分享”按钮，再选“添加到主屏幕”，即可像 App 一样打开。',logout:'退出登录',footer:'这里只显示你有权限访问的 Run。',empty_text:'上传路书后，按 Run 点“保存这个 Run”，它就会出现在这里。'},
 en:{edit:'Edit',archived:n=>`v${n} replaced by a newer upload (history)`,revision:n=>`Revision v${n} to review`,review_n:n=>`Continue v${n} →`,view_future:n=>`View future v${n}`,brand:'School bus navigation',title:'My routes',description:'Each Run is saved separately. Open one to view or continue reviewing.',total:'Accessible trips',active:'Active',draft:'Needs my review',future:'Not yet effective',all:'All accessible',school:'School',sort:'Sort',recent:'Last saved',code:'Run code',clear:'Clear filters',search:'Search Run, school or route…',all_schools:'All schools',runs:n=>`${n} Runs`,stops:n=>`${n} points`,confirmed:(a,b)=>`${a}/${b} points need nothing`,issues:n=>`${n} open issues`,route:'Route',saved:'Last saved',view:'View route →',review:'Continue review →',effective:d=>`Planned for ${d} · manual activation required`,all_confirmed:'All points confirmed',loading:'Loading…',failed:'Could not load the route list. Refresh to try again.',storage:'Saving is not enabled on this server yet.',empty_title:'No saved Runs yet',no_match:'No matching trips',no_match_text:'Try another Run code or clear the filters.',year:y=>`School year ${y} · My workspace`,shift:{AM:'AM',PM:'PM',UNKNOWN:'Shift unknown'},body:{BIG_YELLOW:'Big Yellow',MINIBUS:'Minibus',MINIVAN:'Minivan',UNKNOWN:'Vehicle to confirm'},upload:'Upload route sheet',nav_routes:'Routes',nav_upload:'Upload',nav_account:'Account',account:'Account',close:'Close',signed_in_as:'Signed in as',organization:'Transit authority · Carrier',school_year:'School year',org_note:'To change your transit authority or carrier, contact your platform administrator.',install:'Install on home screen',ios_install:'In Safari, tap Share, then “Add to Home Screen” to open it like an app.',logout:'Sign out',footer:'Only Runs you can access are listed.',empty_text:'Upload a route sheet, then choose “Save this Run” for each Run to see it here.'},
 fr:{edit:'Modifier',archived:n=>`v${n} remplacée par un téléversement plus récent (historique)`,revision:n=>`Révision v${n} à vérifier`,review_n:n=>`Poursuivre v${n} →`,view_future:n=>`Voir la version future v${n}`,brand:'Navigation scolaire',title:'Mes trajets',description:'Chaque Run est enregistré séparément. Ouvrez-le pour le consulter ou poursuivre la vérification.',total:'Trajets accessibles',active:'En vigueur',draft:'À vérifier',future:'Pas encore en vigueur',all:'Tous',school:'École',sort:'Tri',recent:'Dernier enregistrement',code:'Code du Run',clear:'Effacer les filtres',search:'Rechercher un Run, une école ou une ligne…',all_schools:'Toutes les écoles',runs:n=>`${n} Runs`,stops:n=>`${n} points`,confirmed:(a,b)=>`${a}/${b} points sans action requise`,issues:n=>`${n} problèmes ouverts`,route:'Ligne',saved:'Dernier enregistrement',view:'Voir le trajet →',review:'Poursuivre →',effective:d=>`Prévu le ${d} · activation manuelle requise`,all_confirmed:'Tous les points confirmés',loading:'Chargement…',failed:'Impossible de charger la liste. Actualisez pour réessayer.',storage:'L’enregistrement n’est pas encore activé sur ce serveur.',empty_title:'Aucun Run enregistré',no_match:'Aucun trajet trouvé',no_match_text:'Essayez un autre code ou effacez les filtres.',year:y=>`Année scolaire ${y}`,shift:{AM:'Matin',PM:'Après-midi',UNKNOWN:'Période inconnue'},body:{BIG_YELLOW:'Big Yellow',MINIBUS:'Minibus',MINIVAN:'Minivan',UNKNOWN:'Véhicule à confirmer'},upload:'Téléverser un document',nav_routes:'Trajets',nav_upload:'Téléverser',nav_account:'Compte',account:'Compte',close:'Fermer',signed_in_as:'Connecté en tant que',organization:'Autorité de transport · Transporteur',school_year:'Année scolaire',org_note:'Pour changer d’autorité ou de transporteur, contactez l’administrateur de la plateforme.',install:'Installer sur l’écran d’accueil',ios_install:'Dans Safari, touchez Partager puis « Sur l’écran d’accueil » pour l’ouvrir comme une application.',logout:'Se déconnecter',footer:'Seuls les Runs auxquels vous avez accès sont affichés.',empty_text:'Téléversez un document puis choisissez « Enregistrer ce Run » pour le voir ici.'}
};
const LABEL={active:'active',draft:'draft',future:'future'},DOT={active:'teal',draft:'amber',future:'blue'};
let lang='zh',cards=[],filter='all',loaded=false,me=null;
try{const saved=localStorage.getItem('school-nav-lang');if(words[saved])lang=saved;}catch(e){}
const $=s=>document.querySelector(s),w=()=>words[lang];
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function when(iso){if(!iso)return '—';const d=new Date(iso);return isNaN(d)?iso:d.toLocaleString(lang==='zh'?'zh-CN':lang==='fr'?'fr-CA':'en-CA',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});}
// One card per trip identity. The badge shows the active version when there is one; the caller's drafts and future versions are listed separately so they are never confused with it.
function states(c){const s=[];if(c.drafts.length)s.push('draft');if(c.active)s.push('active');if(c.pending.length)s.push('future');return s;}
function primary(c){if(c.active)return ['active',c.active];if(c.drafts.length)return ['draft',c.drafts[c.drafts.length-1]];return ['future',c.pending[0]];}
function link(label,id,cls){const a=node('a',label,cls);a.href=`/school-nav/version?id=${encodeURIComponent(id)}`;return a;}
function card(c){
 const [state,v]=primary(c),el=node('article',undefined,'run-card');el.setAttribute('aria-label',`${c.run} ${w()[LABEL[state]]}`);
 const head=node('div',undefined,'card-head'),left=node('div'),title=node('div',undefined,'run-title');title.append(node('h2',c.run));left.append(title,node('p',c.schools.join(' · ')||'—','school-name'));
 const badge=node('span',undefined,`status-badge status-${state}`);badge.append(node('i',undefined,`dot ${DOT[state]}`),document.createTextNode(w()[LABEL[state]]));head.append(left,badge);
 const meta=node('div',undefined,'card-meta');meta.append(node('span',w().shift[c.shift]||c.shift,'shift'),node('span',undefined,'meta-divider'),node('span',w().stops(v.points_total)),node('span',undefined,'meta-divider'),node('span',w().body[v.body_group]||v.body_group||w().body.UNKNOWN));
 const context=node('div',undefined,'context');context.append(node('span',`${w().route} ${c.main_route}`));
 const many=c.drafts.length>1;for(const d of c.drafts){const progress=node('div',undefined,'progress'),bar=node('span',undefined,'progress-bar'),fill=node('span');fill.style.width=`${d.points_total?(d.points_resolved??d.points_confirmed)/d.points_total*100:0}%`;bar.append(fill);progress.append(bar,node('span',`${c.active||many?w().revision(d.version_no)+' · ':''}${w().confirmed(d.points_resolved??d.points_confirmed,d.points_total)}`));context.append(progress);if(d.open_blocking_issues)context.append(node('span',w().issues(d.open_blocking_issues),'future-date'));}
 for(const f of c.pending)context.append(node('span',w().effective(f.effective_from||'—'),'future-date'));
 for(const a of c.archived||[]){const old=node('a',w().archived(a.version_no),'history-link');old.href=`/school-nav/version?id=${encodeURIComponent(a.version_id)}`;context.append(old);}
 if(c.active&&!c.drafts.length)context.append(node('span',w().all_confirmed));
 const foot=node('div',undefined,'card-footer'),saved=node('span',w().saved,'saved-at');saved.append(node('strong',when(c.last_saved_at)));const actions=node('div',undefined,'card-actions');
 if(c.active)actions.append(link(w().view,c.active.version_id,c.drafts.length?'text-button':'secondary'));for(const f of c.pending)actions.append(link(w().view_future(f.version_no),f.version_id,'text-button'));
 for(const d of c.drafts)actions.append(link(many?w().review_n(d.version_no):w().review,d.version_id,'primary'));
 if(c.active&&!c.drafts.length){const edit=node('button',w().edit,'text-button');edit.type='button';edit.onclick=async()=>{edit.disabled=true;try{const res=await fetch(`/school-nav/api/versions/${encodeURIComponent(c.active.version_id)}/revisions`,{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()}});const data=await res.json();if(!res.ok)throw new Error();location.href=`/school-nav/version?id=${encodeURIComponent(data.version_id)}`;}catch(e){edit.disabled=false;$('#status').textContent=w().failed;$('#status').className='error';}};actions.prepend(edit);}
 foot.append(saved,actions);el.append(head,meta,context,foot);return el;
}
function render(){
 const W=w();document.documentElement.lang=lang==='zh'?'zh-CN':lang;for(const e of document.querySelectorAll('[data-i18n]'))if(typeof W[e.dataset.i18n]==='string')e.textContent=W[e.dataset.i18n];
 $('#search').placeholder=W.search;$('#search').setAttribute('aria-label',W.search);
 const counts={all:cards.length,draft:0,active:0,future:0};for(const c of cards)for(const s of states(c))counts[s]++;
 for(const b of document.querySelectorAll('[data-filter]')){b.replaceChildren(document.createTextNode(`${W[b.dataset.filter]} `),node('span',String(counts[b.dataset.filter])));}
 $('#total').textContent=counts.all;$('#active-total').textContent=counts.active;$('#draft-total').textContent=counts.draft;$('#future-total').textContent=counts.future;
 const years=[...new Set(cards.map(c=>c.school_year))];$('#year').textContent=years.length===1?W.year(years[0]):'';
 renderAccount();
 const schoolSel=$('#school'),chosen=schoolSel.value||'all';schoolSel.replaceChildren(new Option(W.all_schools,'all'),...[...new Set(cards.flatMap(c=>c.schools))].sort().map(s=>new Option(s,s)));schoolSel.value=[...schoolSel.options].some(o=>o.value===chosen)?chosen:'all';
 const q=$('#search').value.trim().toLowerCase(),school=schoolSel.value;
 const list=cards.filter(c=>(filter==='all'||states(c).includes(filter))&&(school==='all'||c.schools.includes(school))&&`${c.run} ${c.main_route} ${c.schools.join(' ')}`.toLowerCase().includes(q)).sort((a,b)=>$('#sort').value==='code'?a.run.localeCompare(b.run):String(b.last_saved_at).localeCompare(String(a.last_saved_at)));
 $('#runs').replaceChildren(...list.map(card));$('#count').textContent=W.runs(list.length);
 $('#empty').hidden=!!list.length||!loaded;$('#empty-title').textContent=cards.length?W.no_match:W.empty_title;$('#empty-text').textContent=cards.length?W.no_match_text:W.empty_text;$('#clear').hidden=!cards.length;$('#empty-upload').hidden=!!cards.length;document.querySelector('.toolbar').hidden=!cards.length;document.querySelector('.tabs-row').hidden=!cards.length;
}
async function load(){
 $('#status').textContent=w().loading;$('#status').className='';
 try{const res=await fetch('/school-nav/api/library',{headers:{Accept:'application/json'}});
  if(res.status===401){location.href='/school-nav/login';return;}
  const body=await res.json().catch(()=>({}));
  if(!res.ok)throw new Error(body.error==='storage_disabled'?'storage':'failed');
  cards=body.runs||[];loaded=true;$('#status').textContent='';$('#overview').hidden=false;$('#library').hidden=false;render();
 }catch(error){$('#status').textContent=w()[error.message==='storage'?'storage':'failed'];$('#status').className='error';}
}
$('#language').value=lang;
$('#language').onchange=e=>{lang=e.target.value;try{localStorage.setItem('school-nav-lang',lang);}catch(err){}if(loaded)render();else if($('#status').textContent)$('#status').textContent=w()[$('#status').className?'failed':'loading'];};
$('#search').addEventListener('input',render);$('#school').onchange=render;$('#sort').onchange=render;
for(const b of document.querySelectorAll('[data-filter]'))b.onclick=()=>{filter=b.dataset.filter;for(const tab of document.querySelectorAll('[data-filter]'))tab.setAttribute('aria-selected',String(tab===b));render();};
$('#clear').onclick=()=>{$('#search').value='';$('#school').value='all';filter='all';for(const tab of document.querySelectorAll('[data-filter]'))tab.setAttribute('aria-selected',String(tab.dataset.filter==='all'));render();};
$('#logout').onclick=async()=>{await fetch('/school-nav/api/logout',{method:'POST'}).catch(()=>{});location.href='/school-nav/login';};
// Account sheet: who is signed in and which organisation (names only), language, install, sign out.
function years(){return [...new Set(cards.map(c=>c.school_year))];}
function renderAccount(){
 const orgs=(me&&me.organizations)||[],org=orgs.map(o=>`${o.authority} · ${o.operator}`).join('；'),y=years();
 $('#org-line').textContent=[orgs.map(o=>o.operator).join(' / '),y.length===1?y[0]:''].filter(Boolean).join(' · ');
 $('#me-email').textContent=(me&&(me.email||me.display_name))||'—';$('#me-org').textContent=org||'—';$('#me-year').textContent=y.join(', ')||'—';
}
async function loadMe(){try{const res=await fetch('/school-nav/api/me',{headers:{Accept:'application/json'}});if(res.ok){me=await res.json();renderAccount();}}catch(e){}}
const sheet=$('#account');
$('#account-open').onclick=()=>{if(sheet.showModal)sheet.showModal();else sheet.setAttribute('open','');};
$('#account-close').onclick=()=>sheet.close?sheet.close():sheet.removeAttribute('open');
sheet.addEventListener('click',e=>{if(e.target===sheet)sheet.close();});
const standalone=window.matchMedia&&matchMedia('(display-mode: standalone)').matches||navigator.standalone===true;
if(!standalone&&/iPhone|iPad|iPod/.test(navigator.userAgent))$('#ios-install').hidden=false;
function offerInstall(){if(window.schoolNavInstall&&!standalone)$('#install').hidden=false;}
document.addEventListener('school-nav-installable',offerInstall);offerInstall();
$('#install').onclick=async()=>{const p=window.schoolNavInstall;if(!p)return;p.prompt();try{await p.userChoice;}catch(e){}window.schoolNavInstall=null;$('#install').hidden=true;};
render();load();loadMe();
// Other pages' bottom navigation opens the Account sheet with /runs#account.
if(location.hash==='#account'){history.replaceState(null,'',location.pathname+location.search);$('#account-open').click();}
