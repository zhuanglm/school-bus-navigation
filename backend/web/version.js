'use strict';
// One saved version from /api/versions/<id>. Students are fetched per stop only when a stop is opened.
const words={
 zh:{back:'← 已保存 Run',back_upload:'← 返回本次上传',progress:{queued:n=>n?`路线检查排队中，前面还有 ${n} 个检查…`:'路线检查排队中，马上开始…',running:(n,sec)=>`正在检查 ${n} 段路线，已用 ${sec} 秒…`,done:'路线检查完成，结果已更新。',failed:'无法读取核对进度。',retry:'重试',not_started:'自动核对没有开始，请点下方“重新检查”。',slow:'检查仍在进行，稍后刷新页面查看结果。'},archived:'已被新上传替代 · 历史记录，不再审核',vehicle:'车型',body:'车身类型',UNKNOWN:'未知 / 待确认',wheelchair:'轮椅配置',wc_no:'无',wc_yes:'有',wc_unknown:'未知',save_vehicle:'保存车型',saving:'正在保存…',saved:r=>`已保存（第 ${r} 次修订）。路段检查需重新运行。`,saved_same:r=>`已保存（第 ${r} 次修订）。`,conflict:'这个草稿已在别处被修改，已重新加载最新内容，请再确认一次。',frozen:'这个版本已冻结，不能直接修改。',failed:'保存失败，请重试。',loading:'正在加载…',load_failed:'无法加载这个 Run。',not_found:'找不到这个 Run，或你没有访问权限。',storage:'服务器尚未启用保存功能。',footer:'这是保存在服务器的待审核草稿或已冻结版本。',state:{DRAFT:'草稿 · 待审核',ACTIVE:'当前生效',PENDING_EFFECTIVE:'尚未生效',SUPERSEDED:'已被取代',REVOKED:'已撤销',NEEDS_REVIEW:'需要复核'},summary:(n,a,b)=>`第 ${n} 版 · ${a}/${b} 点无需处理`,issues:'待处理问题',issue:{MULTI_CANDIDATE:'有多个候选位置',UNLOCATED:'尚未定位',SOURCE_MISMATCH:'路书内部数据不一致'},blocking:'阻止批准',stop:'站点'},
 en:{back_upload:'← Back to this upload',progress:{queued:n=>n?`Route check queued, ${n} ahead…`:'Route check queued, starting…',running:(n,sec)=>`Checking ${n} legs, ${sec} s so far…`,done:'Route check finished; results updated.',failed:'Could not read the check progress.',retry:'Retry',not_started:'The automatic check did not start; press “Recheck” below.',slow:'Still checking; refresh the page later for the results.'},archived:'Replaced by a newer upload · history, no longer reviewed',back:'← Saved Runs',vehicle:'Vehicle',body:'Body type',UNKNOWN:'Unknown / to confirm',wheelchair:'Wheelchair',wc_no:'No',wc_yes:'Yes',wc_unknown:'Unknown',save_vehicle:'Save vehicle',saving:'Saving…',saved:r=>`Saved (revision ${r}). Route checks must run again.`,saved_same:r=>`Saved (revision ${r}).`,conflict:'This draft was changed elsewhere. The latest version was reloaded; please confirm again.',frozen:'This version is frozen and cannot be changed directly.',failed:'Save failed. Please try again.',loading:'Loading…',load_failed:'Could not load this Run.',not_found:'This Run was not found or you do not have access.',storage:'Saving is not enabled on this server yet.',footer:'A draft awaiting review or a frozen version stored on the server.',state:{DRAFT:'Draft · needs review',ACTIVE:'Active',PENDING_EFFECTIVE:'Not yet effective',SUPERSEDED:'Superseded',REVOKED:'Revoked',NEEDS_REVIEW:'Needs review'},summary:(n,a,b)=>`Version ${n} · ${a}/${b} points need nothing`,issues:'Open issues',issue:{MULTI_CANDIDATE:'Several candidate locations',UNLOCATED:'Not located yet',SOURCE_MISMATCH:'Route book is internally inconsistent'},blocking:'Blocks approval',stop:'Stop'},
 fr:{back_upload:'← Retour à cet import',progress:{queued:n=>n?`Vérification en file, ${n} avant…`:'Vérification en file, démarrage…',running:(n,sec)=>`Vérification de ${n} tronçons, ${sec} s…`,done:'Vérification terminée ; résultats mis à jour.',failed:'Impossible de lire l’avancement de la vérification.',retry:'Réessayer',not_started:'La vérification automatique n’a pas démarré ; utiliser « Relancer la vérification » ci-dessous.',slow:'Vérification toujours en cours ; actualisez plus tard.'},archived:'Remplacé par un téléversement plus récent · historique, plus à vérifier',back:'← Runs enregistrés',vehicle:'Véhicule',body:'Type de carrosserie',UNKNOWN:'Inconnu / à confirmer',wheelchair:'Fauteuil roulant',wc_no:'Non',wc_yes:'Oui',wc_unknown:'Inconnu',save_vehicle:'Enregistrer le véhicule',saving:'Enregistrement…',saved:r=>`Enregistré (révision ${r}). Les vérifications du trajet doivent être relancées.`,saved_same:r=>`Enregistré (révision ${r}).`,conflict:'Ce brouillon a été modifié ailleurs. La dernière version a été rechargée ; veuillez confirmer de nouveau.',frozen:'Cette version est figée et ne peut pas être modifiée directement.',failed:'Échec de l’enregistrement. Réessayez.',loading:'Chargement…',load_failed:'Impossible de charger ce Run.',not_found:'Run introuvable ou accès refusé.',storage:'L’enregistrement n’est pas encore activé sur ce serveur.',footer:'Brouillon à vérifier ou version figée enregistrée sur le serveur.',state:{DRAFT:'Brouillon · à vérifier',ACTIVE:'En vigueur',PENDING_EFFECTIVE:'Pas encore en vigueur',SUPERSEDED:'Remplacée',REVOKED:'Révoquée',NEEDS_REVIEW:'À revoir'},summary:(n,a,b)=>`Version ${n} · ${a}/${b} points sans action requise`,issues:'Problèmes ouverts',issue:{MULTI_CANDIDATE:'Plusieurs emplacements possibles',UNLOCATED:'Pas encore localisé',SOURCE_MISMATCH:'Document incohérent'},blocking:'Bloque l’approbation',stop:'Arrêt'}
};
const reviewHelp={
 zh:{title:'只处理异常',steps:['① 系统保存后自动核对：站点位置差、逐道路长度差不超过 30 米视为正常，无需确认、无需说明。','② 棕色站点和“需要处理”列表里的项目才需要你处理；每项都写明是什么、双方数值和差值。','③ 处理完后在“整条路线”中批准。道路、顺序、方向、转弯等路线错误必须修正，不能靠填写说明放行。'],note:'绿色：自动核对正常或人工已确认（文字会区分）。棕色：需要处理。灰色：等待自动核对。',open:'处理此站点',history:'查看此站点的确认记录',details:'查看此站点的核对结果'},
 en:{title:'Handle exceptions only',steps:['1. After saving the system checks automatically: stop offsets and per-road length differences up to 30 m are normal and need no confirmation or note.','2. Only brown stops and items under “Needs handling” need you; each says what it is, both values and the difference.','3. Then approve the whole route. Route errors (roads, order, direction, turns) must be fixed; a note cannot pass them.'],note:'Green: automatically normal or confirmed by a person (the text says which). Brown: needs handling. Grey: waiting for the automatic check.',open:'Handle this stop',history:'View this stop’s confirmation',details:'View this stop’s check result'},
 fr:{title:'Traiter seulement les écarts',steps:['1. Après l’enregistrement, la vérification est automatique : écarts de position et de longueur par rue jusqu’à 30 m sont normaux, sans confirmation ni note.','2. Seuls les arrêts bruns et les éléments « À traiter » vous concernent ; chacun indique l’objet, les deux valeurs et l’écart.','3. Approuvez ensuite le trajet. Les erreurs de trajet (rues, ordre, direction, virages) doivent être corrigées ; une note ne suffit pas.'],note:'Vert : normal automatiquement ou confirmé par une personne (le texte le précise). Brun : à traiter. Gris : vérification automatique en attente.',open:'Traiter cet arrêt',history:'Voir la confirmation de cet arrêt',details:'Voir le résultat de vérification'}
};
const $=s=>document.querySelector(s),w=()=>words[lang];
const id=new URLSearchParams(location.search).get('id')||'';
// Opened from the upload page in this tab while that upload is still live: offer the way back to it.
// A copied or bookmarked link (another tab, another computer) has no record here and shows only the library link.
const fromUpload=(()=>{if(new URLSearchParams(location.search).get('from')!=='upload')return false;
 try{const u=JSON.parse(sessionStorage.getItem('school-nav-upload')||'null');return !!u&&Date.now()-u.created<30*60*1000&&u;}catch(e){return false;}})();
// Back to the page the upload was made on: the mobile upload page, or the desktop preview.
if(fromUpload){$('#back').href=fromUpload.page==='desktop'?'/school-nav/upload?ui=desktop':'/school-nav/upload?ui=mobile';$('#back').removeAttribute('data-i18n');}
let lang='zh',view=null,idemKey=null,statusKey='loading';
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function setStatus(key,error){statusKey=key;$('#status').textContent=key?w()[key]:'';$('#status').className=error?'error':'';}
function render(){
 const W=w();document.documentElement.lang=lang;for(const e of document.querySelectorAll('[data-i18n]'))if(typeof W[e.dataset.i18n]==='string')e.textContent=W[e.dataset.i18n];
 if(statusKey)setStatus(statusKey,$('#status').className==='error');
 if(fromUpload)$('#back').textContent=W.back_upload;
 if(!view)return;
 const helpText=reviewHelp[lang];let help=$('#review-help');if(!help){help=node('section',undefined,'vehicle-panel review-help');help.id='review-help';$('#approval').before(help);}help.hidden=!view.version.editable;help.replaceChildren(node('h2',helpText.title),...helpText.steps.map(text=>node('p',text)),node('p',helpText.note,'hint'));
 const v=view.version;document.title=v.run;$('#title').textContent=`${v.run} · ${v.archived_at?W.archived:W.state[v.lifecycle_state]||v.lifecycle_state}`;
 $('#subtitle').textContent=`${view.header.route||v.main_route} · ${W.summary(v.version_no,v.points_resolved??v.points_confirmed,v.points_total)}`;
 $('#vehicle').hidden=!v.editable;$('#vehicle-body').value=v.body_group||'UNKNOWN';$('#wheelchair').value=v.wheelchair==null?'unknown':String(v.wheelchair);
 const open=view.issues.filter(i=>i.state==='OPEN'),stops=new Map(view.run.stops.map(s=>[s.point_id,s]));$('#issues').hidden=!open.length||v.editable;
 const box=$('#issues');box.replaceChildren(node('h2',`${W.issues} (${open.length})`));const list=node('ul');
 for(const i of open){const s=stops.get(i.object_id),li=node('li',`${s?`${W.stop} ${s.seq} ${s.name} · `:''}${W.issue[i.kind]||i.kind}${i.blocking?` · ${W.blocking}`:''}`);list.append(li);}box.append(list);
 const run=view.run;  // student counts come with the view; no names are ever fetched
 if(v.editable){
  run.onReviewStop=goToStopReview;run.reviewStopLabel=stop=>stop.location_state==='CONFIRMED'?helpText.history:stop.review?.state==='NEEDS_REVIEW'?helpText.open:helpText.details;
  // Every candidate position is part of the map extent, so unlocated points can still be placed by hand.
  run.onStopSelect=stop=>{if(window.pointReview.state.busy)return;if(window.pointReview.state.selected!==stop.point_id){Object.assign(window.pointReview.state,{selected:stop.point_id,editing:null,edit:null,placing:false,message:''});refreshReview();}};
  run.review=Object.assign(window.pointReview.marks(view,reviewCtx()),{locations:view.run.stops.flatMap(s=>s.candidates.map(c=>c.coordinates))});
 }
 mapSection=window.routeMap(run,lang);$('#map').replaceChildren(mapSection);
 $('#review').hidden=!v.editable;if(v.editable)refreshReview();else $('#review').replaceChildren();
}
let checksActive=true,mapSection=null,watching=false,rewatch=false,approval=null,approvalMsg='',approvalError=false;
const approvalWords={
 zh:{title:'整条路线',checks:{turn_restriction_relations:'地图转弯限制',vehicle_dimensions:'车辆尺寸限制'},items:{points_resolved:'站点位置：自动核对正常或已人工处理',not_yet_verified:'尚未实现的检查（如实列出，不影响批准）',segments_checked:'全部路段已按当前内容检查完成',no_blocking_issues:'没有未处理的阻止问题',access:'你有这条行程的访问权',effective_date_confirmed:'生效日期已确认'},effective:'生效日期（留空表示今天）',approve:'批准整条路线',approving:'正在批准…',approved:'已批准并冻结。',pending:(d,tz)=>`已批准，计划 ${d} 生效（${tz}）。到日期后仍需人工启用，不会自动切换。`,activate:'启用此版本',not_yet:(d)=>`${d} 之前不能启用。`,activated:'已启用。',edit:'编辑（建立修订草稿）',edit_hint:'修改会建立你自己的修订草稿，当前版本保持不变。',blocked:'还不能批准：',baseline:'这条行程的当前生效版本已变化，请重新打开后再批准。',failed:'操作失败，请重试。',frozen:'此版本已冻结，内容不能直接修改。'},
 en:{title:'Whole route',checks:{turn_restriction_relations:'map turn restrictions',vehicle_dimensions:'vehicle dimension limits'},items:{points_resolved:'Stop positions: automatically normal or handled by a person',not_yet_verified:'Checks not implemented yet (listed, do not block)',segments_checked:'All segments checked for the current content',no_blocking_issues:'No open blocking issues',access:'You have access to this trip',effective_date_confirmed:'Effective date confirmed'},effective:'Effective date (empty = today)',approve:'Approve whole route',approving:'Approving…',approved:'Approved and frozen.',pending:(d,tz)=>`Approved for ${d} (${tz}). It must still be activated manually on or after that date.`,activate:'Activate this version',not_yet:(d)=>`Cannot be activated before ${d}.`,activated:'Activated.',edit:'Edit (create revision draft)',edit_hint:'Edits go into your own revision draft; this version stays unchanged.',blocked:'Not ready to approve:',baseline:'The active version of this trip changed. Reopen and approve again.',failed:'Something went wrong. Please try again.',frozen:'This version is frozen and cannot be edited directly.'},
 fr:{title:'Trajet complet',checks:{turn_restriction_relations:'restrictions de virage',vehicle_dimensions:'dimensions du véhicule'},items:{points_resolved:'Positions : normales automatiquement ou traitées',not_yet_verified:'Vérifications non encore faites (listées, non bloquantes)',segments_checked:'Tous les tronçons vérifiés pour le contenu actuel',no_blocking_issues:'Aucun problème bloquant ouvert',access:'Vous avez accès à ce trajet',effective_date_confirmed:'Date d’entrée en vigueur confirmée'},effective:'Date d’entrée en vigueur (vide = aujourd’hui)',approve:'Approuver le trajet',approving:'Approbation…',approved:'Approuvé et figé.',pending:(d,tz)=>`Approuvé pour le ${d} (${tz}). Activation manuelle requise à partir de cette date.`,activate:'Activer cette version',not_yet:(d)=>`Impossible d’activer avant le ${d}.`,activated:'Activé.',edit:'Modifier (créer un brouillon)',edit_hint:'Les modifications vont dans votre brouillon ; cette version reste inchangée.',blocked:'Pas encore prêt :',baseline:'La version en vigueur a changé. Rouvrez puis approuvez de nouveau.',failed:'Échec. Réessayez.',frozen:'Version figée : contenu non modifiable directement.'}
};
async function loadApproval(){
 const res=await fetch(`/school-nav/api/versions/${encodeURIComponent(id)}/approval`,{cache:'no-store'});approval=res.ok?await res.json():null;renderApproval();
}
async function approvalPost(path,body,headers){
 const res=await fetch(`/school-nav/api/versions/${encodeURIComponent(id)}/${path}`,{method:'POST',headers:Object.assign({'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},headers||{}),body:JSON.stringify(body||{})});
 return [res,await res.json().catch(()=>({}))];
}
function renderApproval(){
 const box=$('#approval'),A=approvalWords[lang];if(!approval||!view){box.hidden=true;return;}
 box.hidden=false;box.replaceChildren(node('h2',A.title));
 if(approvalMsg){const m=node('p',approvalMsg,approvalError?'error':'review-ok');m.setAttribute('role','status');box.append(m);}
 if(approval.content_state==='DRAFT'&&approval.items){
  const list=node('ul',undefined,'approval-items');for(const item of approval.items)list.append(item.info?node('li',`ℹ ${A.items[item.code]||item.code}${item.checks?.length?`: ${item.checks.map(c=>(A.checks||{})[c]||c).join(', ')}`:''}`,'hint'):node('li',`${item.ok?'✓':'✗'} ${A.items[item.code]||item.code}${!item.ok&&item.count?` (${item.count})`:''}`,item.ok?'check-passed':'check-conflict'));box.append(list);
  const form=node('form');const label=node('label');label.append(node('span',A.effective));const date=node('input');date.type='date';date.id='effective-from';if(approval.required_effective_from){date.value=approval.required_effective_from;date.disabled=true;}label.append(date);
  const go=node('button',A.approve);go.type='submit';go.disabled=!approval.ready;form.append(label,go);
  form.onsubmit=async e=>{e.preventDefault();go.disabled=true;approvalMsg=A.approving;approvalError=false;
   const [res,data]=await approvalPost('approve',{effective_from:date.value||null,expected_active_version_id:approval.active_version_id},{'If-Match':`"${view.version.draft_revision}"`});
   approvalMsg=res.ok?(data.lifecycle_state==='ACTIVE'?A.approved:A.pending(data.effective_from,data.timezone)):data.error==='baseline_changed'?A.baseline:data.error==='approval_blocked'?A.blocked:A.failed;approvalError=!res.ok;
   await fetchView();await loadApproval();};
  box.append(form);return;}
 box.append(node('p',A.frozen,'hint'));
 if(approval.lifecycle_state==='PENDING_EFFECTIVE'){box.append(node('p',A.pending(approval.effective_from,approval.timezone)));
  const act=node('button',A.activate);act.type='button';act.disabled=!approval.can_activate;if(!approval.can_activate)box.append(node('p',A.not_yet(approval.effective_from),'hint'));
  act.onclick=async()=>{const [res,data]=await approvalPost('activate',{expected_active_version_id:approval.active_version_id});approvalMsg=res.ok?A.activated:data.error==='baseline_changed'?A.baseline:A.failed;approvalError=!res.ok;await fetchView();await loadApproval();};box.append(act);}
 const edit=node('button',A.edit);edit.type='button';edit.onclick=async()=>{const [res,data]=await approvalPost('revisions');if(res.ok)location.href=`/school-nav/version?id=${encodeURIComponent(data.version_id)}${fromUpload?'&from=upload':''}`;else{approvalMsg=A.failed;approvalError=true;renderApproval();}};
 box.append(node('p',A.edit_hint,'hint'),edit);
}
function goToStopReview(stop){
 if(window.pointReview.state.busy)return;
 if(window.pointReview.state.selected!==stop.point_id)Object.assign(window.pointReview.state,{selected:stop.point_id,editing:null,edit:null,placing:false,message:''});refreshReview();
 const detail=$('#review .review-detail');if(detail){detail.setAttribute('tabindex','-1');detail.scrollIntoView({behavior:'smooth',block:'start'});detail.focus({preventScroll:true});}
}
function reviewCtx(){return {lang,versionId:id,checksActive,canPlace:!!mapSection?.canPlace,select(pid){const stop=view.run.stops.find(s=>s.point_id===pid);if(stop)goToStopReview(stop);},refresh:refreshReview,reload:fetchView,watchChecks,finishPoint(){const pane=$('#review');pane.scrollTop=0;pane.scrollIntoView({behavior:'smooth',block:'start'});}};}
function refreshReview(){
 if(!view?.version.editable)return;
 const ctx=reviewCtx(),pane=$('#review'),top=pane.scrollTop;pane.replaceChildren(window.pointReview.render(view,ctx));pane.scrollTop=top;  // a save never jumps the pane
 mapSection?.updateReview(window.pointReview.marks(view,ctx));
}
async function fetchView(){
 const res=await fetch(`/school-nav/api/versions/${encodeURIComponent(id)}`,{cache:'no-store'});
 if(!res.ok)throw new Error('load_failed');view=await res.json();render();if(view.version.editable)loadApproval();
}
// While a recheck is queued or running, show its progress from this version's own check status, then reload once.
function showProgress(state,text){
 const box=$('#check-progress');if(!box)return;
 box.hidden=!state;box.className='check-progress '+(state||'');
 box.replaceChildren(node('span',text||''));
 if(state==='queued'||state==='running'){const track=node('div',undefined,'progress-track');track.append(node('div',undefined,'progress-bar'));box.append(track);}
 if(state==='error'){const retry=node('button',w().progress.retry,'secondary');retry.type='button';retry.onclick=()=>{showProgress(null);watchChecks(false);};box.append(' ',retry);}
}
// Some point or leg has no automatic result yet.
const unchecked=()=>!!view&&(view.run.stops.some(s=>s.review?.state==='NOT_CHECKED')||view.run.map.segments.some(s=>s.check_state==='NOT_CHECKED'));
function setChecksActive(on){if(checksActive!==on){checksActive=on;refreshReview();}}
async function queueCheck(){
 try{const res=await fetch(`/school-nav/api/versions/${encodeURIComponent(id)}/recheck`,{method:'POST',headers:{'Content-Type':'application/json','If-Match':`"${view.version.draft_revision}"`,'Idempotency-Key':crypto.randomUUID()},body:'{}'});return res.ok;}
 catch(e){return false;}
}
async function watchChecks(atLoad){
 if(watching){rewatch=true;return;}  // a check queued meanwhile: the running watcher looks again
 watching=true;let seen=!atLoad,reread=false,queued=false;  // after a change the results are reloaded even if the check already finished
 const P=()=>w().progress;
 try{for(let i=0;i<480;i++){
   rewatch=false;
   let res=null;try{res=await fetch(`/school-nav/api/versions/${encodeURIComponent(id)}/checks`,{cache:'no-store'});}catch(e){}
   if(res?.status===401){location.href='/school-nav/login';return;}
   if(!res?.ok){setChecksActive(false);showProgress('error',P().failed);break;}  // say so: a silent stop looks like "waiting"
   const data=await res.json(),job=data.jobs.find(j=>j.state==='RUNNING')||data.jobs.find(j=>j.state==='QUEUED');
   if(!job&&rewatch){seen=true;await new Promise(r=>setTimeout(r,500));continue;}
   if(!job){
    if(seen){setChecksActive(false);showProgress('done',P().done);await fetchView();setTimeout(()=>{if(!watching)showProgress(null);},6000);break;}
    // Opened while a check was finishing: the page was read before its results were written. Read it again.
    if(unchecked()&&data.jobs.length&&!reread){reread=true;await fetchView();}
    // Still nothing checked and no check queued: start one instead of leaving the page waiting.
    if(unchecked()&&view.version.editable&&!queued){queued=true;if(await queueCheck()){seen=true;continue;}
     setChecksActive(false);showProgress('slow',P().not_started);break;}
    setChecksActive(false);showProgress(null);break;}
   seen=true;setChecksActive(true);
   if(job.state==='RUNNING'){const since=Date.parse(job.started_at?.endsWith('Z')||/[+-]\d\d:\d\d$/.test(job.started_at||'')?job.started_at:(job.started_at||'')+'Z');
    showProgress('running',P().running(data.segments.length,Number.isFinite(since)?Math.max(0,Math.round((Date.now()-since)/1000)):0));}
   else showProgress('queued',P().queued(job.queue_ahead||0));
   if(i>=120)showProgress('slow',P().slow);
   // Every 2 s for 4 minutes, then every 10 s for about an hour more: a finished check still refreshes the page.
   await new Promise(r=>setTimeout(r,i<120?2000:10000));}}
 finally{watching=false;}
}
async function load(){
 setStatus('loading');
 try{const res=await fetch(`/school-nav/api/versions/${encodeURIComponent(id)}`,{cache:'no-store'});
  if(res.status===401){location.href='/school-nav/login';return;}
  const body=await res.json().catch(()=>({}));
  if(!res.ok)throw new Error(res.status===404?'not_found':body.error==='storage_disabled'?'storage':'load_failed');
  view=body;setStatus('');render();loadApproval();if(view.version.editable)watchChecks(true);  // a check may already be running
 }catch(error){view=null;setStatus(words.zh[error.message]?error.message:'load_failed',true);}
}
function vehicleChoice(){const wc=$('#wheelchair').value;return {body_group:$('#vehicle-body').value,wheelchair_accessible:wc==='unknown'?null:wc==='true',basis:'user_confirmed'};}
for(const sel of ['#vehicle-body','#wheelchair'])$(sel).addEventListener('change',()=>{idemKey=null;});
$('#vehicle-form').onsubmit=async e=>{
 e.preventDefault();const msg=$('#vehicle-msg'),button=$('#vehicle-save');button.disabled=true;msg.className='hint';msg.textContent=w().saving;
 // The same key is reused on retry so a lost response cannot apply the change twice.
 idemKey=idemKey||crypto.randomUUID();
 try{const res=await fetch(`/school-nav/api/versions/${encodeURIComponent(id)}/vehicle`,{method:'PUT',headers:{'Content-Type':'application/json','If-Match':`"${view.version.draft_revision}"`,'Idempotency-Key':idemKey},body:JSON.stringify(vehicleChoice())});
  const body=await res.json().catch(()=>({}));
  if(res.status===412){idemKey=null;await load();msg.textContent=w().conflict;msg.className='error';return;}
  if(res.status===409){msg.textContent=w().frozen;msg.className='error';return;}
  if(!res.ok)throw new Error('failed');
  idemKey=null;await load();msg.textContent=body.recheck_job_id?w().saved(body.draft_revision):w().saved_same(body.draft_revision);
 }catch(error){msg.textContent=w().failed;msg.className='error';}
 finally{button.disabled=false;}
};
$('#language').onchange=e=>{lang=e.target.value;render();renderApproval();};
$('#logout').onclick=async()=>{await fetch('/school-nav/api/logout',{method:'POST'}).catch(()=>{});location.href='/school-nav/login';};
render();load();
