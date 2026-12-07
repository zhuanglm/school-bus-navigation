'use strict';
// One saved version from /api/versions/<id>. Students are fetched per stop only when a stop is opened.
const words={
 zh:{back:'← 已保存 Run',vehicle:'车型',body:'车身类型',UNKNOWN:'未知 / 待确认',wheelchair:'轮椅配置',wc_no:'无',wc_yes:'有',wc_unknown:'未知',save_vehicle:'保存车型',saving:'正在保存…',saved:r=>`已保存（第 ${r} 次修订）。路段检查需重新运行。`,saved_same:r=>`已保存（第 ${r} 次修订）。`,conflict:'这个草稿已在别处被修改，已重新加载最新内容，请再确认一次。',frozen:'这个版本已冻结，不能直接修改。',failed:'保存失败，请重试。',loading:'正在加载…',load_failed:'无法加载这个 Run。',not_found:'找不到这个 Run，或你没有访问权限。',storage:'服务器尚未启用保存功能。',footer:'这是保存在服务器的待审核草稿或已冻结版本。学生资料只在点开站点时按站解密显示。',state:{DRAFT:'草稿 · 待审核',ACTIVE:'当前生效',PENDING_EFFECTIVE:'尚未生效',SUPERSEDED:'已被取代',REVOKED:'已撤销',NEEDS_REVIEW:'需要复核'},summary:(n,a,b)=>`第 ${n} 版 · ${a}/${b} 点已确认`,issues:'待处理问题',issue:{MULTI_CANDIDATE:'有多个候选位置',UNLOCATED:'尚未定位',SOURCE_MISMATCH:'路书与地图位置不一致'},blocking:'阻止批准',stop:'站点'},
 en:{back:'← Saved Runs',vehicle:'Vehicle',body:'Body type',UNKNOWN:'Unknown / to confirm',wheelchair:'Wheelchair',wc_no:'No',wc_yes:'Yes',wc_unknown:'Unknown',save_vehicle:'Save vehicle',saving:'Saving…',saved:r=>`Saved (revision ${r}). Route checks must run again.`,saved_same:r=>`Saved (revision ${r}).`,conflict:'This draft was changed elsewhere. The latest version was reloaded; please confirm again.',frozen:'This version is frozen and cannot be changed directly.',failed:'Save failed. Please try again.',loading:'Loading…',load_failed:'Could not load this Run.',not_found:'This Run was not found or you do not have access.',storage:'Saving is not enabled on this server yet.',footer:'A draft awaiting review or a frozen version stored on the server. Student details are decrypted per stop only when opened.',state:{DRAFT:'Draft · needs review',ACTIVE:'Active',PENDING_EFFECTIVE:'Not yet effective',SUPERSEDED:'Superseded',REVOKED:'Revoked',NEEDS_REVIEW:'Needs review'},summary:(n,a,b)=>`Version ${n} · ${a}/${b} points confirmed`,issues:'Open issues',issue:{MULTI_CANDIDATE:'Several candidate locations',UNLOCATED:'Not located yet',SOURCE_MISMATCH:'Route book and map disagree'},blocking:'Blocks approval',stop:'Stop'},
 fr:{back:'← Runs enregistrés',vehicle:'Véhicule',body:'Type de carrosserie',UNKNOWN:'Inconnu / à confirmer',wheelchair:'Fauteuil roulant',wc_no:'Non',wc_yes:'Oui',wc_unknown:'Inconnu',save_vehicle:'Enregistrer le véhicule',saving:'Enregistrement…',saved:r=>`Enregistré (révision ${r}). Les vérifications du trajet doivent être relancées.`,saved_same:r=>`Enregistré (révision ${r}).`,conflict:'Ce brouillon a été modifié ailleurs. La dernière version a été rechargée ; veuillez confirmer de nouveau.',frozen:'Cette version est figée et ne peut pas être modifiée directement.',failed:'Échec de l’enregistrement. Réessayez.',loading:'Chargement…',load_failed:'Impossible de charger ce Run.',not_found:'Run introuvable ou accès refusé.',storage:'L’enregistrement n’est pas encore activé sur ce serveur.',footer:'Brouillon à vérifier ou version figée enregistrée sur le serveur. Les données d’élèves sont déchiffrées arrêt par arrêt, à l’ouverture.',state:{DRAFT:'Brouillon · à vérifier',ACTIVE:'En vigueur',PENDING_EFFECTIVE:'Pas encore en vigueur',SUPERSEDED:'Remplacée',REVOKED:'Révoquée',NEEDS_REVIEW:'À revoir'},summary:(n,a,b)=>`Version ${n} · ${a}/${b} points confirmés`,issues:'Problèmes ouverts',issue:{MULTI_CANDIDATE:'Plusieurs emplacements possibles',UNLOCATED:'Pas encore localisé',SOURCE_MISMATCH:'Le document et la carte divergent'},blocking:'Bloque l’approbation',stop:'Arrêt'}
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
 const v=view.version;document.title=v.run;$('#title').textContent=`${v.run} · ${W.state[v.lifecycle_state]||v.lifecycle_state}`;
 $('#subtitle').textContent=`${view.header.route||v.main_route} · ${W.summary(v.version_no,v.points_confirmed,v.points_total)}`;
 $('#vehicle').hidden=!v.editable;$('#vehicle-body').value=v.body_group||'UNKNOWN';$('#wheelchair').value=v.wheelchair==null?'unknown':String(v.wheelchair);
 const open=view.issues.filter(i=>i.state==='OPEN'),stops=new Map(view.run.stops.map(s=>[s.point_id,s]));$('#issues').hidden=!open.length||v.editable;
 const box=$('#issues');box.replaceChildren(node('h2',`${W.issues} (${open.length})`));const list=node('ul');
 for(const i of open){const s=stops.get(i.object_id),li=node('li',`${s?`${W.stop} ${s.seq} ${s.name} · `:''}${W.issue[i.kind]||i.kind}${i.blocking?` · ${W.blocking}`:''}`);list.append(li);}box.append(list);
 const run=Object.assign(view.run,{loadStudents});
 if(v.editable){
  // Every candidate position is part of the map extent, so unlocated points can still be placed by hand.
  run.onStopSelect=stop=>{if(window.pointReview.state.selected!==stop.point_id){Object.assign(window.pointReview.state,{selected:stop.point_id,message:''});refreshReview();}};
  run.review=Object.assign(window.pointReview.marks(view,reviewCtx()),{locations:view.run.stops.flatMap(s=>s.candidates.map(c=>c.coordinates))});
 }
 mapSection=window.routeMap(run,lang);$('#map').replaceChildren(mapSection);
 $('#review').hidden=!v.editable;if(v.editable)refreshReview();
}
let mapSection=null,watching=false;
function reviewCtx(){return {lang,versionId:id,canPlace:!!mapSection?.canPlace,select(pid){Object.assign(window.pointReview.state,{selected:pid,message:''});refreshReview();},refresh:refreshReview,reload:fetchView,watchChecks};}
function refreshReview(){
 if(!view?.version.editable)return;
 const ctx=reviewCtx();$('#review').replaceChildren(window.pointReview.render(view,ctx));
 mapSection?.updateReview(window.pointReview.marks(view,ctx));
}
async function fetchView(){
 const res=await fetch(`../api/versions/${encodeURIComponent(id)}`,{cache:'no-store'});
 if(!res.ok)throw new Error('load_failed');view=await res.json();render();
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
  view=body;setStatus('');render();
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
$('#language').onchange=e=>{lang=e.target.value;render();};
$('#logout').onclick=async()=>{await fetch('../api/logout',{method:'POST'}).catch(()=>{});location.href='login';};
render();load();
