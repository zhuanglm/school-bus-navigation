'use strict';
// One saved version from /api/versions/<id>. Students are fetched per stop only when a stop is opened.
const words={
 zh:{back:'← 已保存 Run',vehicle:'车型',body:'车身类型',UNKNOWN:'未知 / 待确认',wheelchair:'轮椅配置',wc_no:'无',wc_yes:'有',wc_unknown:'未知',save_vehicle:'保存车型',saving:'正在保存…',saved:r=>`已保存（第 ${r} 次修订）。路段检查需重新运行。`,saved_same:r=>`已保存（第 ${r} 次修订）。`,conflict:'这个草稿已在别处被修改，已重新加载最新内容，请再确认一次。',frozen:'这个版本已冻结，不能直接修改。',failed:'保存失败，请重试。',loading:'正在加载…',load_failed:'无法加载这个 Run。',not_found:'找不到这个 Run，或你没有访问权限。',storage:'服务器尚未启用保存功能。',footer:'这是保存在服务器的待审核草稿或已冻结版本。学生资料只在点开站点时按站解密显示。',state:{DRAFT:'草稿 · 待审核',ACTIVE:'当前生效',PENDING_EFFECTIVE:'尚未生效',SUPERSEDED:'已被取代',REVOKED:'已撤销',NEEDS_REVIEW:'需要复核'},summary:(n,a,b)=>`第 ${n} 版 · ${a}/${b} 点已确认`,issues:'待处理问题',issue:{MULTI_CANDIDATE:'有多个候选位置',UNLOCATED:'尚未定位',SOURCE_MISMATCH:'路书与地图位置不一致'},blocking:'阻止批准',stop:'站点'},
 en:{back:'← Saved Runs',vehicle:'Vehicle',body:'Body type',UNKNOWN:'Unknown / to confirm',wheelchair:'Wheelchair',wc_no:'No',wc_yes:'Yes',wc_unknown:'Unknown',save_vehicle:'Save vehicle',saving:'Saving…',saved:r=>`Saved (revision ${r}). Route checks must run again.`,saved_same:r=>`Saved (revision ${r}).`,conflict:'This draft was changed elsewhere. The latest version was reloaded; please confirm again.',frozen:'This version is frozen and cannot be changed directly.',failed:'Save failed. Please try again.',loading:'Loading…',load_failed:'Could not load this Run.',not_found:'This Run was not found or you do not have access.',storage:'Saving is not enabled on this server yet.',footer:'A draft awaiting review or a frozen version stored on the server. Student details are decrypted per stop only when opened.',state:{DRAFT:'Draft · needs review',ACTIVE:'Active',PENDING_EFFECTIVE:'Not yet effective',SUPERSEDED:'Superseded',REVOKED:'Revoked',NEEDS_REVIEW:'Needs review'},summary:(n,a,b)=>`Version ${n} · ${a}/${b} points confirmed`,issues:'Open issues',issue:{MULTI_CANDIDATE:'Several candidate locations',UNLOCATED:'Not located yet',SOURCE_MISMATCH:'Route book and map disagree'},blocking:'Blocks approval',stop:'Stop'},
 fr:{back:'← Runs enregistrés',vehicle:'Véhicule',body:'Type de carrosserie',UNKNOWN:'Inconnu / à confirmer',wheelchair:'Fauteuil roulant',wc_no:'Non',wc_yes:'Oui',wc_unknown:'Inconnu',save_vehicle:'Enregistrer le véhicule',saving:'Enregistrement…',saved:r=>`Enregistré (révision ${r}). Les vérifications du trajet doivent être relancées.`,saved_same:r=>`Enregistré (révision ${r}).`,conflict:'Ce brouillon a été modifié ailleurs. La dernière version a été rechargée ; veuillez confirmer de nouveau.',frozen:'Cette version est figée et ne peut pas être modifiée directement.',failed:'Échec de l’enregistrement. Réessayez.',loading:'Chargement…',load_failed:'Impossible de charger ce Run.',not_found:'Run introuvable ou accès refusé.',storage:'L’enregistrement n’est pas encore activé sur ce serveur.',footer:'Brouillon à vérifier ou version figée enregistrée sur le serveur. Les données d’élèves sont déchiffrées arrêt par arrêt, à l’ouverture.',state:{DRAFT:'Brouillon · à vérifier',ACTIVE:'En vigueur',PENDING_EFFECTIVE:'Pas encore en vigueur',SUPERSEDED:'Remplacée',REVOKED:'Révoquée',NEEDS_REVIEW:'À revoir'},summary:(n,a,b)=>`Version ${n} · ${a}/${b} points confirmés`,issues:'Problèmes ouverts',issue:{MULTI_CANDIDATE:'Plusieurs emplacements possibles',UNLOCATED:'Pas encore localisé',SOURCE_MISMATCH:'Le document et la carte divergent'},blocking:'Bloque l’approbation',stop:'Arrêt'}
};
const reviewHelp={
 zh:{title:'确认站点位置',steps:['① 点击地图上的站点，或下方站点列表。','② 在“候选位置”中选中正确的位置；需要调整时再点地图放置。','③ 点击“确认并保存此点”。系统保存后自动重新检查路线。'],note:'绿色站点表示已确认；其他站点仍需确认，棕色是按路书推算的候选位置。全部点位确认、路线问题处理完成后，才能在“整条路线”中批准。',open:'去确认此站点',history:'查看此站点的确认记录'},
 en:{title:'Confirm stop positions',steps:['1. Select a stop on the map or in the stop list.','2. Choose the correct candidate position; place a point on the map only if it needs adjusting.','3. Select “Confirm and save this point”. Route checks run after saving.'],note:'Green stops are confirmed; brown stops still need confirmation. Approve the whole route separately after confirming points and resolving issues.',open:'Review this stop position',history:'View this stop’s confirmation'},
 fr:{title:'Confirmer les arrêts',steps:['1. Sélectionnez un arrêt sur la carte ou dans la liste.','2. Choisissez la bonne position proposée ; placez un point sur la carte seulement pour la corriger.','3. Cliquez sur « Confirmer et enregistrer ce point ». Le trajet sera revérifié.'],note:'Vert : confirmé. Brun : à confirmer. L’approbation du trajet complet est une étape distincte, après la confirmation des points et le traitement des problèmes.',open:'Vérifier la position de cet arrêt',history:'Voir la confirmation de cet arrêt'}
};
const $=s=>document.querySelector(s),w=()=>words[lang];
const id=new URLSearchParams(location.search).get('id')||'';
let lang='zh',view=null,idemKey=null,statusKey='loading';
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function setStatus(key,error){statusKey=key;$('#status').textContent=key?w()[key]:'';$('#status').className=error?'error':'';}
async function loadStudents(stop){
 const res=await fetch(`../api/versions/${encodeURIComponent(id)}/stops/${encodeURIComponent(stop.stop_id)}/students`,{cache:'no-store'});
 if(!res.ok)throw new Error('students');return (await res.json()).students;
}
function render(){
 const W=w();document.documentElement.lang=lang;for(const e of document.querySelectorAll('[data-i18n]'))if(typeof W[e.dataset.i18n]==='string')e.textContent=W[e.dataset.i18n];
 if(statusKey)setStatus(statusKey,$('#status').className==='error');
 if(!view)return;
 const helpText=reviewHelp[lang];let help=$('#review-help');if(!help){help=node('section',undefined,'vehicle-panel review-help');help.id='review-help';$('#approval').before(help);}help.hidden=!view.version.editable;help.replaceChildren(node('h2',helpText.title),...helpText.steps.map(text=>node('p',text)),node('p',helpText.note,'hint'));
 const v=view.version;document.title=v.run;$('#title').textContent=`${v.run} · ${W.state[v.lifecycle_state]||v.lifecycle_state}`;
 $('#subtitle').textContent=`${view.header.route||v.main_route} · ${W.summary(v.version_no,v.points_confirmed,v.points_total)}`;
 $('#vehicle').hidden=!v.editable;$('#vehicle-body').value=v.body_group||'UNKNOWN';$('#wheelchair').value=v.wheelchair==null?'unknown':String(v.wheelchair);
 const open=view.issues.filter(i=>i.state==='OPEN'),stops=new Map(view.run.stops.map(s=>[s.point_id,s]));$('#issues').hidden=!open.length||v.editable;
 const box=$('#issues');box.replaceChildren(node('h2',`${W.issues} (${open.length})`));const list=node('ul');
 for(const i of open){const s=stops.get(i.object_id),li=node('li',`${s?`${W.stop} ${s.seq} ${s.name} · `:''}${W.issue[i.kind]||i.kind}${i.blocking?` · ${W.blocking}`:''}`);list.append(li);}box.append(list);
 const run=Object.assign(view.run,{loadStudents});
 if(v.editable){
  run.onReviewStop=goToStopReview;run.reviewStopLabel=stop=>stop.location_state==='CONFIRMED'?helpText.history:helpText.open;
  // Every candidate position is part of the map extent, so unlocated points can still be placed by hand.
  run.onStopSelect=stop=>{if(window.pointReview.state.selected!==stop.point_id){Object.assign(window.pointReview.state,{selected:stop.point_id,message:''});refreshReview();}};
  run.review=Object.assign(window.pointReview.marks(view,reviewCtx()),{locations:view.run.stops.flatMap(s=>s.candidates.map(c=>c.coordinates))});
 }
 mapSection=window.routeMap(run,lang);$('#map').replaceChildren(mapSection);
 $('#review').hidden=!v.editable;if(v.editable)refreshReview();else $('#review').replaceChildren();
}
let mapSection=null,watching=false,approval=null,approvalMsg='',approvalError=false;
const approvalWords={
 zh:{title:'整条路线',items:{points_confirmed:'全部点位已确认',segments_checked:'全部路段已按当前内容检查完成',no_blocking_issues:'没有未处理的阻止问题',access:'你有这条行程的访问权',effective_date_confirmed:'生效日期已确认'},effective:'生效日期（留空表示今天）',approve:'批准整条路线',approving:'正在批准…',approved:'已批准并冻结。',pending:(d,tz)=>`已批准，计划 ${d} 生效（${tz}）。到日期后仍需人工启用，不会自动切换。`,activate:'启用此版本',not_yet:(d)=>`${d} 之前不能启用。`,activated:'已启用。',edit:'编辑（建立修订草稿）',edit_hint:'修改会建立你自己的修订草稿，当前版本保持不变。',blocked:'还不能批准：',baseline:'这条行程的当前生效版本已变化，请重新打开后再批准。',failed:'操作失败，请重试。',frozen:'此版本已冻结，内容不能直接修改。'},
 en:{title:'Whole route',items:{points_confirmed:'All points confirmed',segments_checked:'All segments checked for the current content',no_blocking_issues:'No open blocking issues',access:'You have access to this trip',effective_date_confirmed:'Effective date confirmed'},effective:'Effective date (empty = today)',approve:'Approve whole route',approving:'Approving…',approved:'Approved and frozen.',pending:(d,tz)=>`Approved for ${d} (${tz}). It must still be activated manually on or after that date.`,activate:'Activate this version',not_yet:(d)=>`Cannot be activated before ${d}.`,activated:'Activated.',edit:'Edit (create revision draft)',edit_hint:'Edits go into your own revision draft; this version stays unchanged.',blocked:'Not ready to approve:',baseline:'The active version of this trip changed. Reopen and approve again.',failed:'Something went wrong. Please try again.',frozen:'This version is frozen and cannot be edited directly.'},
 fr:{title:'Trajet complet',items:{points_confirmed:'Tous les points confirmés',segments_checked:'Tous les tronçons vérifiés pour le contenu actuel',no_blocking_issues:'Aucun problème bloquant ouvert',access:'Vous avez accès à ce trajet',effective_date_confirmed:'Date d’entrée en vigueur confirmée'},effective:'Date d’entrée en vigueur (vide = aujourd’hui)',approve:'Approuver le trajet',approving:'Approbation…',approved:'Approuvé et figé.',pending:(d,tz)=>`Approuvé pour le ${d} (${tz}). Activation manuelle requise à partir de cette date.`,activate:'Activer cette version',not_yet:(d)=>`Impossible d’activer avant le ${d}.`,activated:'Activé.',edit:'Modifier (créer un brouillon)',edit_hint:'Les modifications vont dans votre brouillon ; cette version reste inchangée.',blocked:'Pas encore prêt :',baseline:'La version en vigueur a changé. Rouvrez puis approuvez de nouveau.',failed:'Échec. Réessayez.',frozen:'Version figée : contenu non modifiable directement.'}
};
async function loadApproval(){
 const res=await fetch(`../api/versions/${encodeURIComponent(id)}/approval`,{cache:'no-store'});approval=res.ok?await res.json():null;renderApproval();
}
async function approvalPost(path,body,headers){
 const res=await fetch(`../api/versions/${encodeURIComponent(id)}/${path}`,{method:'POST',headers:Object.assign({'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()},headers||{}),body:JSON.stringify(body||{})});
 return [res,await res.json().catch(()=>({}))];
}
function renderApproval(){
 const box=$('#approval'),A=approvalWords[lang];if(!approval||!view){box.hidden=true;return;}
 box.hidden=false;box.replaceChildren(node('h2',A.title));
 if(approvalMsg){const m=node('p',approvalMsg,approvalError?'error':'review-ok');m.setAttribute('role','status');box.append(m);}
 if(approval.content_state==='DRAFT'&&approval.items){
  const list=node('ul',undefined,'approval-items');for(const item of approval.items)list.append(node('li',`${item.ok?'✓':'✗'} ${A.items[item.code]||item.code}${!item.ok&&item.count?` (${item.count})`:''}`,item.ok?'check-passed':'check-conflict'));box.append(list);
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
 const edit=node('button',A.edit);edit.type='button';edit.onclick=async()=>{const [res,data]=await approvalPost('revisions');if(res.ok)location.href=`version?id=${encodeURIComponent(data.version_id)}`;else{approvalMsg=A.failed;approvalError=true;renderApproval();}};
 box.append(node('p',A.edit_hint,'hint'),edit);
}
function goToStopReview(stop){
 Object.assign(window.pointReview.state,{selected:stop.point_id,message:''});refreshReview();
 const detail=$('#review .review-detail');if(detail){detail.setAttribute('tabindex','-1');detail.scrollIntoView({behavior:'smooth',block:'start'});detail.focus({preventScroll:true});}
}
function reviewCtx(){return {lang,versionId:id,canPlace:!!mapSection?.canPlace,select(pid){const stop=view.run.stops.find(s=>s.point_id===pid);if(stop)goToStopReview(stop);},refresh:refreshReview,reload:fetchView,watchChecks};}
function refreshReview(){
 if(!view?.version.editable)return;
 const ctx=reviewCtx();$('#review').replaceChildren(window.pointReview.render(view,ctx));
 mapSection?.updateReview(window.pointReview.marks(view,ctx));
}
async function fetchView(){
 const res=await fetch(`../api/versions/${encodeURIComponent(id)}`,{cache:'no-store'});
 if(!res.ok)throw new Error('load_failed');view=await res.json();render();if(view.version.editable)loadApproval();
}
// While a recheck is queued or running, poll this version's own check status, then reload once.
async function watchChecks(){
 if(watching)return;watching=true;
 try{for(let i=0;i<40;i++){await new Promise(r=>setTimeout(r,3000));
   const res=await fetch(`../api/versions/${encodeURIComponent(id)}/checks`,{cache:'no-store'});if(!res.ok)break;
   const data=await res.json();if(!data.jobs.some(j=>j.state==='QUEUED'||j.state==='RUNNING')){await fetchView();break;}}}
 finally{watching=false;}
}
async function load(){
 setStatus('loading');
 try{const res=await fetch(`../api/versions/${encodeURIComponent(id)}`,{cache:'no-store'});
  if(res.status===401){location.href='login';return;}
  const body=await res.json().catch(()=>({}));
  if(!res.ok)throw new Error(res.status===404?'not_found':body.error==='storage_disabled'?'storage':'load_failed');
  view=body;setStatus('');render();loadApproval();
 }catch(error){view=null;setStatus(words.zh[error.message]?error.message:'load_failed',true);}
}
function vehicleChoice(){const wc=$('#wheelchair').value;return {body_group:$('#vehicle-body').value,wheelchair_accessible:wc==='unknown'?null:wc==='true',basis:'user_confirmed'};}
for(const sel of ['#vehicle-body','#wheelchair'])$(sel).addEventListener('change',()=>{idemKey=null;});
$('#vehicle-form').onsubmit=async e=>{
 e.preventDefault();const msg=$('#vehicle-msg'),button=$('#vehicle-save');button.disabled=true;msg.className='hint';msg.textContent=w().saving;
 // The same key is reused on retry so a lost response cannot apply the change twice.
 idemKey=idemKey||crypto.randomUUID();
 try{const res=await fetch(`../api/versions/${encodeURIComponent(id)}/vehicle`,{method:'PUT',headers:{'Content-Type':'application/json','If-Match':`"${view.version.draft_revision}"`,'Idempotency-Key':idemKey},body:JSON.stringify(vehicleChoice())});
  const body=await res.json().catch(()=>({}));
  if(res.status===412){idemKey=null;await load();msg.textContent=w().conflict;msg.className='error';return;}
  if(res.status===409){msg.textContent=w().frozen;msg.className='error';return;}
  if(!res.ok)throw new Error('failed');
  idemKey=null;await load();msg.textContent=body.recheck_job_id?w().saved(body.draft_revision):w().saved_same(body.draft_revision);
 }catch(error){msg.textContent=w().failed;msg.className='error';}
 finally{button.disabled=false;}
};
$('#language').onchange=e=>{lang=e.target.value;render();renderApproval();};
$('#logout').onclick=async()=>{await fetch('../api/logout',{method:'POST'}).catch(()=>{});location.href='login';};
render();load();
