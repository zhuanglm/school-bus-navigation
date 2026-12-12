'use strict';
// Saved Run library: real data from /api/library only. No student data is requested or shown here.
const words={
 zh:{route_only:r=>`线路 ${r}`,route_title:(r,b)=>`线路 ${r} · ${b}`,group_runs:n=>`${n} 个 Run`,group_attention:n=>`${n} 个待处理`,group_pending:n=>`${n} 个待生效`,group_draft:n=>`${n} 个草稿`,need_items:n=>`${n} 项待处理`,approved:'已批准',pending_badge:'待生效',draft_ready:'草稿 · 可批准',draft_v:n=>`草稿 v${n}`,active_v:n=>`生效 v${n}`,pending_v:n=>`待生效 v${n}`,points_n:n=>`${n} 个路点`,saved_ago:d=>`保存于 ${d}`,flash_saved:r=>`路线已更新：${r} 已保存为草稿`,upload_parsing:f=>`本次上传正在后台解析（${f||'PDF'}），尚未保存`,upload_ready:f=>`本次上传已解析，还有 Run 未保存（${f||'PDF'}）`,upload_back:'继续本次上传 →',upload_expired:'结果已过期，请重新上传',upload_again:'重新上传 →',dismiss:'关闭',expand:'展开',collapse:'收起',search_hint:'搜索 Run（如 DEM.101）或线路…',archived:n=>`第 ${n} 版已被新上传替代（历史）`,revision:n=>`待确认修订 第 ${n} 版`,review_n:n=>`继续审核第 ${n} 版 →`,view_future:n=>`查看未生效第 ${n} 版`,brand:'校车导航',title:'我的路线',description:'每个 Run 独立保存，打开即可查看或继续审核。',total:'可访问行程',active:'当前生效',draft:'待我确认',future:'尚未生效',all:'全部可访问',school:'学校',sort:'排序',recent:'最近保存',code:'Run 编号',clear:'清除筛选',search:'搜索 Run、学校或主线路…',all_schools:'全部学校',runs:n=>`${n} 个 Run`,stops:n=>`${n} 个路点`,confirmed:(a,b)=>`${a}/${b} 点无需处理`,issues:n=>`${n} 个待处理问题`,route:'主线路',saved:'最近保存',view:'查看路线 →',review:'继续审核 →',effective:d=>`计划 ${d} 生效 · 需人工启用`,all_confirmed:'全部路点已确认',loading:'正在加载…',failed:'无法加载路线列表，请刷新重试。',storage:'服务器尚未启用保存功能。',empty_title:'还没有已保存的 Run',no_match:'没有找到对应行程',no_match_text:'试试其他 Run 编号，或清除筛选条件。',year:y=>`${y} 学年 · 我的工作台`,shift:{AM:'早班',PM:'晚班',UNKNOWN:'班次未知'},body:{BIG_YELLOW:'Big Yellow',MINIBUS:'Minibus',MINIVAN:'Minivan',UNKNOWN:'车型待确认'},upload:'上传路书',nav_routes:'线路',nav_upload:'上传',nav_account:'我的',account:'我的',close:'关闭',signed_in_as:'登录账号',organization:'运输局 · 公司',school_year:'学年',org_note:'更改运输局或公司请联系平台管理员。',install:'安装到主屏幕',ios_install:'在 Safari 中点“分享”按钮，再选“添加到主屏幕”，即可像 App 一样打开。',logout:'退出登录',footer:'这里只显示你有权限访问的 Run。',empty_text:'上传路书后，按 Run 点“保存这个 Run”，它就会出现在这里。'},
 en:{route_only:r=>`Route ${r}`,route_title:(r,b)=>`Route ${r} · ${b}`,group_runs:n=>`${n} run${n===1?'':'s'}`,group_attention:n=>`${n} need${n===1?'s':''} attention`,group_pending:n=>`${n} pending effective`,group_draft:n=>`${n} draft${n===1?'':'s'}`,need_items:n=>`${n} item${n===1?'':'s'} need attention`,approved:'Approved',pending_badge:'Pending effective',draft_ready:'Draft · ready to approve',draft_v:n=>`Draft v${n}`,active_v:n=>`Active v${n}`,pending_v:n=>`Pending v${n}`,points_n:n=>`${n} stops`,saved_ago:d=>`Saved ${d}`,flash_saved:r=>`Route updated: ${r} saved as a draft`,upload_parsing:f=>`Your upload is parsing in the background (${f||'PDF'}); not saved yet`,upload_ready:f=>`Your upload is parsed; some runs are not saved (${f||'PDF'})`,upload_back:'Continue this upload →',upload_expired:'The result has expired. Please upload again.',upload_again:'Upload again →',dismiss:'Dismiss',expand:'Expand',collapse:'Collapse',search_hint:'Search Run (e.g. DEM.101) or route…',archived:n=>`v${n} replaced by a newer upload (history)`,revision:n=>`Revision v${n} to review`,review_n:n=>`Continue v${n} →`,view_future:n=>`View future v${n}`,brand:'School bus navigation',title:'My routes',description:'Each Run is saved separately. Open one to view or continue reviewing.',total:'Accessible trips',active:'Active',draft:'Needs my review',future:'Not yet effective',all:'All accessible',school:'School',sort:'Sort',recent:'Last saved',code:'Run code',clear:'Clear filters',search:'Search Run, school or route…',all_schools:'All schools',runs:n=>`${n} Runs`,stops:n=>`${n} points`,confirmed:(a,b)=>`${a}/${b} points need nothing`,issues:n=>`${n} open issues`,route:'Route',saved:'Last saved',view:'View route →',review:'Continue review →',effective:d=>`Planned for ${d} · manual activation required`,all_confirmed:'All points confirmed',loading:'Loading…',failed:'Could not load the route list. Refresh to try again.',storage:'Saving is not enabled on this server yet.',empty_title:'No saved Runs yet',no_match:'No matching trips',no_match_text:'Try another Run code or clear the filters.',year:y=>`School year ${y} · My workspace`,shift:{AM:'AM',PM:'PM',UNKNOWN:'Shift unknown'},body:{BIG_YELLOW:'Big Yellow',MINIBUS:'Minibus',MINIVAN:'Minivan',UNKNOWN:'Vehicle to confirm'},upload:'Upload route sheet',nav_routes:'Routes',nav_upload:'Upload',nav_account:'Account',account:'Account',close:'Close',signed_in_as:'Signed in as',organization:'Transit authority · Carrier',school_year:'School year',org_note:'To change your transit authority or carrier, contact your platform administrator.',install:'Install on home screen',ios_install:'In Safari, tap Share, then “Add to Home Screen” to open it like an app.',logout:'Sign out',footer:'Only Runs you can access are listed.',empty_text:'Upload a route sheet, then choose “Save this Run” for each Run to see it here.'},
 fr:{route_only:r=>`Circuit ${r}`,route_title:(r,b)=>`Circuit ${r} · ${b}`,group_runs:n=>`${n} trajet${n===1?'':'s'}`,group_attention:n=>`${n} à traiter`,group_pending:n=>`${n} en attente`,group_draft:n=>`${n} brouillon${n===1?'':'s'}`,need_items:n=>`${n} élément${n===1?'':'s'} à traiter`,approved:'Approuvé',pending_badge:'En attente',draft_ready:'Brouillon · prêt à approuver',draft_v:n=>`Brouillon v${n}`,active_v:n=>`En vigueur v${n}`,pending_v:n=>`En attente v${n}`,points_n:n=>`${n} arrêts`,saved_ago:d=>`Enregistré ${d}`,flash_saved:r=>`Trajet mis à jour : ${r} enregistré comme brouillon`,upload_parsing:f=>`Votre import est en cours d’analyse (${f||'PDF'}); pas encore enregistré`,upload_ready:f=>`Votre import est analysé; des trajets ne sont pas enregistrés (${f||'PDF'})`,upload_back:'Continuer cet import →',upload_expired:'Le résultat a expiré. Importez de nouveau.',upload_again:'Importer de nouveau →',dismiss:'Fermer',expand:'Afficher',collapse:'Masquer',search_hint:'Rechercher un trajet (ex. DEM.101) ou un circuit…',archived:n=>`v${n} remplacée par un téléversement plus récent (historique)`,revision:n=>`Révision v${n} à vérifier`,review_n:n=>`Poursuivre v${n} →`,view_future:n=>`Voir la version future v${n}`,brand:'Navigation scolaire',title:'Mes trajets',description:'Chaque Run est enregistré séparément. Ouvrez-le pour le consulter ou poursuivre la vérification.',total:'Trajets accessibles',active:'En vigueur',draft:'À vérifier',future:'Pas encore en vigueur',all:'Tous',school:'École',sort:'Tri',recent:'Dernier enregistrement',code:'Code du Run',clear:'Effacer les filtres',search:'Rechercher un Run, une école ou une ligne…',all_schools:'Toutes les écoles',runs:n=>`${n} Runs`,stops:n=>`${n} points`,confirmed:(a,b)=>`${a}/${b} points sans action requise`,issues:n=>`${n} problèmes ouverts`,route:'Ligne',saved:'Dernier enregistrement',view:'Voir le trajet →',review:'Poursuivre →',effective:d=>`Prévu le ${d} · activation manuelle requise`,all_confirmed:'Tous les points confirmés',loading:'Chargement…',failed:'Impossible de charger la liste. Actualisez pour réessayer.',storage:'L’enregistrement n’est pas encore activé sur ce serveur.',empty_title:'Aucun Run enregistré',no_match:'Aucun trajet trouvé',no_match_text:'Essayez un autre code ou effacez les filtres.',year:y=>`Année scolaire ${y}`,shift:{AM:'Matin',PM:'Après-midi',UNKNOWN:'Période inconnue'},body:{BIG_YELLOW:'Big Yellow',MINIBUS:'Minibus',MINIVAN:'Minivan',UNKNOWN:'Véhicule à confirmer'},upload:'Téléverser un document',nav_routes:'Trajets',nav_upload:'Téléverser',nav_account:'Compte',account:'Compte',close:'Fermer',signed_in_as:'Connecté en tant que',organization:'Autorité de transport · Transporteur',school_year:'Année scolaire',org_note:'Pour changer d’autorité ou de transporteur, contactez l’administrateur de la plateforme.',install:'Installer sur l’écran d’accueil',ios_install:'Dans Safari, touchez Partager puis « Sur l’écran d’accueil » pour l’ouvrir comme une application.',logout:'Se déconnecter',footer:'Seuls les Runs auxquels vous avez accès sont affichés.',empty_text:'Téléversez un document puis choisissez « Enregistrer ce Run » pour le voir ici.'}
};
const LABEL={active:'active',draft:'draft',future:'future'},DOT={active:'teal',draft:'amber',future:'blue'};
let lang='zh',cards=[],filter='all',loaded=false,me=null;
try{const saved=localStorage.getItem('school-nav-lang');if(words[saved])lang=saved;}catch(e){}
const $=s=>document.querySelector(s),w=()=>words[lang];
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function when(iso){if(!iso)return '—';const d=new Date(iso),min=Math.round((Date.now()-d)/60000);if(!isNaN(d)&&min>=0&&min<24*60&&window.Intl?.RelativeTimeFormat){const r=new Intl.RelativeTimeFormat(lang==='zh'?'zh-CN':lang,{numeric:'auto'});return min<60?r.format(-min,'minute'):r.format(-Math.round(min/60),'hour');}
 return when2(iso);}
function when2(iso){if(!iso)return '—';const d=new Date(iso);return isNaN(d)?iso:d.toLocaleString(lang==='zh'?'zh-CN':lang==='fr'?'fr-CA':'en-CA',{month:'short',day:'numeric',hour:'2-digit',minute:'2-digit'});}
// One card per trip identity. The badge shows the active version when there is one; the caller's drafts and future versions are listed separately so they are never confused with it.
function states(c){const s=[];if(c.drafts.length)s.push('draft');if(c.active)s.push('active');if(c.pending.length)s.push('future');return s;}
function primary(c){if(c.active)return ['active',c.active];if(c.drafts.length)return ['draft',c.drafts[c.drafts.length-1]];return ['future',c.pending[0]];}
function link(label,id,cls){const a=node('a',label,cls);a.href=`/school-nav/version?id=${encodeURIComponent(id)}`;return a;}
function card(c){
 const [state,v]=primary(c),W=w(),need=attention(c),el=node('article',undefined,'run-card'+(need?' needs-attention':''));el.setAttribute('aria-label',`${c.run} ${W[LABEL[state]]}`);
 const head=node('div',undefined,'card-head'),code=node('span',c.run,'run-code');
 const [tone,text]=need?['draft',W.need_items(need)]:c.drafts.length?['draft',W.draft_ready]:c.active?['active',W.approved]:['future',W.pending_badge];
 const badge=node('span',undefined,`status-badge status-${tone}`);badge.append(node('i',undefined,`dot ${DOT[tone]}`),document.createTextNode(text));head.append(code,badge);
 const meta=node('div',undefined,'card-meta');[(state==='draft'?W.draft_v:state==='active'?W.active_v:W.pending_v)(v.version_no),W.points_n(v.points_total),W.shift[c.shift]||c.shift,W.saved_ago(when(c.last_saved_at))].forEach((x,i)=>{if(i)meta.append(node('span',undefined,'meta-divider'));meta.append(node('span',x));});
 const schoolLine=node('p',c.schools.join(' · '),'school-name');schoolLine.hidden=!c.schools.length;
 const context=node('div',undefined,'context');
 const many=c.drafts.length>1;for(const d of c.drafts){const progress=node('div',undefined,'progress'),bar=node('span',undefined,'progress-bar'),fill=node('span');fill.style.width=`${d.points_total?(d.points_resolved??d.points_confirmed)/d.points_total*100:0}%`;bar.append(fill);progress.append(bar,node('span',`${c.active||many?w().revision(d.version_no)+' · ':''}${w().confirmed(d.points_resolved??d.points_confirmed,d.points_total)}`));context.append(progress);if(d.open_blocking_issues)context.append(node('span',w().issues(d.open_blocking_issues),'future-date'));}
 for(const f of c.pending)context.append(node('span',w().effective(f.effective_from||'—'),'future-date'));
 for(const a of c.archived||[]){const old=node('a',w().archived(a.version_no),'history-link');old.href=`/school-nav/version?id=${encodeURIComponent(a.version_id)}`;context.append(old);}
 if(c.active&&!c.drafts.length)context.append(node('span',w().all_confirmed));
 const foot=node('div',undefined,'card-footer');const actions=node('div',undefined,'card-actions');
 if(c.active)actions.append(link(w().view,c.active.version_id,c.drafts.length?'text-button':'secondary'));for(const f of c.pending)actions.append(link(w().view_future(f.version_no),f.version_id,'text-button'));
 for(const d of c.drafts)actions.append(link(many?w().review_n(d.version_no):w().review,d.version_id,'primary'));
 if(c.active&&!c.drafts.length){const edit=node('button',w().edit,'text-button');edit.type='button';edit.onclick=async()=>{edit.disabled=true;try{const res=await fetch(`/school-nav/api/versions/${encodeURIComponent(c.active.version_id)}/revisions`,{method:'POST',headers:{'Idempotency-Key':crypto.randomUUID()}});const data=await res.json();if(!res.ok)throw new Error();location.href=`/school-nav/version?id=${encodeURIComponent(data.version_id)}`;}catch(e){edit.disabled=false;$('#status').textContent=w().failed;$('#status').className='error';}};actions.prepend(edit);}
 foot.append(actions);el.append(head,meta,schoolLine,context,foot);return el;
}
// Points still to handle in the caller's drafts (automatic and confirmed points need nothing) plus blocking issues.
// Blocking issues usually sit on those same points, so the larger number is shown, not the sum.
function attention(c){return c.drafts.reduce((n,d)=>n+Math.max(Math.max(0,(d.points_total||0)-(d.points_resolved??d.points_confirmed??0)),d.open_blocking_issues||0),0);
}
function render(){
 const W=w();document.documentElement.lang=lang==='zh'?'zh-CN':lang;for(const e of document.querySelectorAll('[data-i18n]'))if(typeof W[e.dataset.i18n]==='string')e.textContent=W[e.dataset.i18n];
 $('#search').placeholder=W.search_hint;$('#search').setAttribute('aria-label',W.search_hint);
 const years=[...new Set(cards.map(c=>c.school_year))];$('#year').textContent=years.length===1?W.year(years[0]):'';
 renderAccount();renderBanners();
 const q=$('#search').value.trim().toLowerCase();
 const list=cards.filter(c=>`${c.run} ${c.main_route} ${c.schools.join(' ')}`.toLowerCase().includes(q));
 // One group per main route (design 2026-12-12): attention first, then most recently saved.
 const groups=new Map();for(const c of list){if(!groups.has(c.main_route))groups.set(c.main_route,[]);groups.get(c.main_route).push(c);}
 const ordered=[...groups.entries()].map(([route,runs])=>({route,runs:runs.sort((a,b)=>attention(b)-attention(a)||a.run.localeCompare(b.run)),need:runs.filter(c=>attention(c)>0).length,
  last:runs.reduce((m,c)=>String(c.last_saved_at)>m?String(c.last_saved_at):m,'')})).sort((a,b)=>(b.need>0)-(a.need>0)||b.last.localeCompare(a.last));
 $('#runs').replaceChildren(...ordered.map(g=>group(g,q||ordered.length===1)));$('#count').textContent=W.runs(list.length);
 $('#empty').hidden=!!list.length||!loaded;$('#empty-title').textContent=cards.length?W.no_match:W.empty_title;$('#empty-text').textContent=cards.length?W.no_match_text:W.empty_text;$('#clear').hidden=!cards.length;$('#empty-upload').hidden=!!cards.length;document.querySelector('.toolbar').hidden=!cards.length;
}
const openRoutes=new Set(JSON.parse(sessionStorage.getItem('school-nav-open-routes')||'[]'));
function group(g,forceOpen){const W=w(),expanded=forceOpen||openRoutes.has(g.route),box=node('section',undefined,'route-group'+(expanded?' open':''));
 const bodies=[...new Set(g.runs.map(c=>primary(c)[1].body_group||'UNKNOWN'))];
 const pending=g.runs.filter(c=>c.pending.length).length,drafts=g.runs.filter(c=>c.drafts.length&&!attention(c)).length;
 const head=node('button',undefined,'group-head');head.type='button';head.setAttribute('aria-expanded',String(expanded));
 const badge=node('span',g.route,'route-badge'+(g.need?' attention':'')),text=node('span',undefined,'group-text');
 const title=node('strong',undefined,'group-title');title.append(document.createTextNode(W.route_only(g.route)),...bodies.map(b=>vehicleIcon(b,W.body[b]||b)));
 text.append(title,node('span',[W.group_runs(g.runs.length),g.need&&W.group_attention(g.need),drafts&&W.group_draft(drafts),pending&&W.group_pending(pending)].filter(Boolean).join(' · ')));
 const chevron=node('span',undefined,'chevron');chevron.setAttribute('aria-hidden','true');head.append(badge,text,chevron);
 const body=node('div',undefined,'group-body');body.hidden=!expanded;body.append(...g.runs.map(card));
 head.onclick=()=>{const now=body.hidden;body.hidden=!now;head.setAttribute('aria-expanded',String(now));box.classList.toggle('open',now);
  if(now)openRoutes.add(g.route);else openRoutes.delete(g.route);try{sessionStorage.setItem('school-nav-open-routes',JSON.stringify([...openRoutes]));}catch(e){}};
 box.append(head,body);return box;}
// Vehicle icons for the group title (same drawings as the upload page's vehicle buttons; the name is the label).
const VEHICLE_PATHS={MINIVAN:'M3 16V9l3-3h11l4 5v5H3Zm0-5h18M7 16v2m10-2v2',MINIBUS:'M4 17V7c0-2 13-2 15 0l1 4v6H4Zm0-6h16M8 17v2m9-2v2',
 BIG_YELLOW:'M3 17V6c0-2 18-2 18 0v11H3Zm0-6h18M7 17v2m10-2v2M7 14h.01M17 14h.01',UNKNOWN:'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM9.5 9.5a2.5 2.5 0 1 1 3.5 2.3c-.6.3-1 .8-1 1.5V14M12 17h.01'};
function vehicleIcon(kind,label){const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg'),path=document.createElementNS(ns,'path');
 svg.setAttribute('viewBox','0 0 24 24');svg.setAttribute('class','vehicle-icon vehicle-'+kind.toLowerCase());svg.setAttribute('role','img');svg.setAttribute('aria-label',label);
 const tip=document.createElementNS(ns,'title');tip.textContent=label;path.setAttribute('d',VEHICLE_PATHS[kind]||VEHICLE_PATHS.UNKNOWN);svg.append(tip,path);return svg;}
// A save from the upload page, and an upload still parsing or unsaved in this tab (mobile upload page).
function renderBanners(){const W=w();let flash=null,upload=null;
 try{flash=JSON.parse(sessionStorage.getItem('school-nav-flash')||'null');upload=JSON.parse(sessionStorage.getItem('school-nav-upload')||'null');}catch(e){}
 const f=$('#flash');f.hidden=!(flash&&Date.now()-flash.at<10*60*1000);if(!f.hidden)$('#flash-text').textContent=W.flash_saved(flash.run);
 // "Continue this upload" sits apart from the saved Run cards: a temporary result, not a draft (UI-DESIGN part 3 §1).
 const mine=upload&&upload.page!=='desktop',runs=upload?.runs||[],open=mine&&(!runs.length||runs.some(r=>!r.saved&&!r.kept));
 const expired=open&&(uploadGone||Date.now()-upload.created>=30*60*1000);const u=$('#upload-banner');u.hidden=!open;u.classList.toggle('expired',!!expired);
 if(open){$('#upload-text').textContent=expired?W.upload_expired:runs.length?W.upload_ready(upload.file):W.upload_parsing(upload.file);$('#upload-back').textContent=expired?W.upload_again:W.upload_back;}}
// The server keeps the result in memory only: after a restart it is gone even within 30 minutes. Ask once.
let uploadGone=false;
async function checkUpload(){let u=null;try{u=JSON.parse(sessionStorage.getItem('school-nav-upload')||'null');}catch(e){}
 if(!u||u.page==='desktop'||!u.id||Date.now()-u.created>=30*60*1000)return;
 try{const res=await fetch(`/school-nav/api/jobs/${encodeURIComponent(u.id)}`,{headers:{'X-Job-Token':u.token},cache:'no-store'});
  if(res.status===404||res.status===410){uploadGone=true;renderBanners();}}catch(e){}}
async function load(){
 $('#status').textContent=w().loading;$('#status').className='';
 try{const res=await fetch('/school-nav/api/library',{headers:{Accept:'application/json'}});
  if(res.status===401){location.href='/school-nav/login';return;}
  const body=await res.json().catch(()=>({}));
  if(!res.ok)throw new Error(body.error==='storage_disabled'?'storage':'failed');
  cards=body.runs||[];loaded=true;$('#status').textContent='';$('#overview').hidden=false;$('#library').hidden=false;render();
 }catch(error){$('#status').textContent=w()[error.message==='storage'?'storage':'failed'];$('#status').className='error';}
}
function langChips(){for(const b of document.querySelectorAll('#language button'))b.setAttribute('aria-pressed',String(b.dataset.lang===lang));}
for(const b of document.querySelectorAll('#language button'))b.onclick=()=>{lang=b.dataset.lang;langChips();try{localStorage.setItem('school-nav-lang',lang);}catch(err){}if(loaded)render();else{renderBanners();if($('#status').textContent)$('#status').textContent=w()[$('#status').className?'failed':'loading'];}};
langChips();
$('#search').addEventListener('input',render);$('#clear').onclick=()=>{$('#search').value='';render();};
$('#flash-close').onclick=()=>{try{sessionStorage.removeItem('school-nav-flash');}catch(e){}$('#flash').hidden=true;};
$('#logout').onclick=async()=>{await fetch('/school-nav/api/logout',{method:'POST'}).catch(()=>{});location.href='/school-nav/login';};
// Account sheet: who is signed in and which organisation (names only), language, install, sign out.
function years(){return [...new Set(cards.map(c=>c.school_year))];}
function renderAccount(){
 const orgs=(me&&me.organizations)||[],org=orgs.map(o=>`${o.authority} · ${o.operator}`).join('；'),y=years();
 $('#org-line').textContent=[orgs.map(o=>o.operator).join(' / '),y.length===1?y[0]:''].filter(Boolean).join(' · ');
 $('#authority-line').textContent=[...new Set(orgs.map(o=>o.authority))].join(' / ');$('#me-email').textContent=(me&&(me.email||me.display_name))||'—';$('#me-org').textContent=org||'—';$('#me-year').textContent=y.join(', ')||'—';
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
render();load();loadMe();checkUpload();
// Other pages' bottom navigation opens the Account sheet with /runs#account.
if(location.hash==='#account'){history.replaceState(null,'',location.pathname+location.search);$('#account-open').click();}
