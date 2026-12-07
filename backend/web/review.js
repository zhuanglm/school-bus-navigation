'use strict';
// Point review for one saved draft. Clicking a marker or a candidate only previews; nothing changes on the
// server until "Save draft" or "Confirm and save this point". Every save is one server transaction with the
// current draft revision (If-Match) and a per-attempt idempotency key.
const reviewWords={
 zh:{title:'逐点审核',progress:(a,b,n)=>`已确认 ${a}/${b} 个点 · 待处理问题 ${n} 个`,state:{UNLOCATED:'未定位',HAS_CANDIDATES:'有候选',PENDING_REVIEW:'已选未确认',CONFIRMED:'已确认'},role:'点位角色',roles:{STOP:'普通站点',TURN:'转向控制点',SCHOOL_ENTRY:'学校入口',SCHOOL_EXIT:'学校出口',SCHOOL_STOP:'学校停靠点'},raw:'路书原文',before:'到达本点前',after:'离开本点后',candidates:'候选位置',reference:'地图参考，仅供比较',rederived:'锚点变化后重新推算',old:'旧候选',manual:'手工位置',place:'在地图上点选或拖动',placing:'点地图放置位置，可拖动标记微调',stop_place:'结束放置',lat:'纬度',lon:'经度',basis:'依据',basis_hint:'手工位置、选地图参考、多个候选中选择、改角色或重新打开时必填',save:'保存草稿（不确认）',confirm:'确认并保存此点',reopen:'重新打开此点',saving:'正在保存…',saved:r=>`已保存（第 ${r} 次修订）。相关路段已排队重检。`,saved_plain:r=>`已保存（第 ${r} 次修订）。`,conflict:'这个草稿已在别处被修改，已加载最新内容。你的本地选择仍保留，请核对后再保存。',failed:'保存失败，请重试。',errors:{basis_required:'请填写依据。',position_source_required:'请选择一个候选或放置手工位置。',invalid_position:'坐标无效。',candidate_mismatch:'候选不属于这个点。',version_frozen:'版本已冻结，不能修改。'},decision:(a,t)=>`当前决定：${a} · ${t}`,actions:{SAVE_SELECTION:'保存草稿',CONFIRM:'确认',REOPEN:'重新打开'},none_selected:'选择地图上的站点或下面列表中的点开始审核。',checks:'路线检查',check:{NOT_CHECKED:'未检查',QUEUED:'排队中',RUNNING:'检查中',PASSED:'通过',CONFLICT:'有问题',FAILED:'检查失败',STALE:'需重新检查'},not_current:'（不是当前输入的结果）',recheck:'重新检查',recheck_queued:'已排队重新检查。',issues:'问题',accept:'接受差异',accept_hint:'写明人工核对的依据；系统不判断差异来自路书还是地图，也不会移动站点',accepted:'已接受',incomplete:'同名道路重复经过，无法逐段拆分，距离核对未完成',dist:r=>`${r.road||'整段'}：路书 ${(r.distance_raw||[]).join(' + ')}（${r.expected_m} m）· 地图 ${r.matched_m} m · 差 ${r.deviation_m} m（原文显示精度 ±${+r.tolerance_m.toPrecision(3)} m，仅供参考）`,kinds:{MULTI_CANDIDATE:'有多个候选位置',UNLOCATED:'尚未定位',SOURCE_MISMATCH:'路书内部数据不一致',DISTANCE_MISMATCH:'距离待核对（道路、顺序、方向一致）',MISSING_ROAD:'点不在路书道路上或缺少道路',DISCONNECTED:'按路书道路、方向和转向无法连通',U_TURN:'路书含掉头',CHECK_NOT_IMPLEMENTED:'转向限制和车辆尺寸尚未校验',BASELINE_CHANGED:'锚点改变，需重新确认'},segment:(a,b)=>`${a} → ${b}`,not_approval:'确认单个点不等于批准整条路线。'},
 en:{title:'Point review',progress:(a,b,n)=>`${a}/${b} points confirmed · ${n} open issues`,state:{UNLOCATED:'Not located',HAS_CANDIDATES:'Has candidates',PENDING_REVIEW:'Selected, not confirmed',CONFIRMED:'Confirmed'},role:'Point role',roles:{STOP:'Stop',TURN:'Turn control point',SCHOOL_ENTRY:'School entrance',SCHOOL_EXIT:'School exit',SCHOOL_STOP:'School stopping point'},raw:'Route-book text',before:'Before this point',after:'After this point',candidates:'Candidate positions',reference:'Map reference, comparison only',rederived:'Re-derived after anchor change',old:'Older candidate',manual:'Manual position',place:'Place or drag on the map',placing:'Click the map to place; drag the marker to adjust',stop_place:'Stop placing',lat:'Latitude',lon:'Longitude',basis:'Basis',basis_hint:'Required for manual positions, map references, choosing among candidates, role changes and reopening',save:'Save draft (not confirmed)',confirm:'Confirm and save this point',reopen:'Reopen this point',saving:'Saving…',saved:r=>`Saved (revision ${r}). Affected segments are queued for rechecking.`,saved_plain:r=>`Saved (revision ${r}).`,conflict:'This draft was changed elsewhere and the latest version was loaded. Your local choice is kept; check it and save again.',failed:'Save failed. Please try again.',errors:{basis_required:'Please give a basis.',position_source_required:'Choose one candidate or place a manual position.',invalid_position:'Invalid coordinates.',candidate_mismatch:'That candidate belongs to another point.',version_frozen:'This version is frozen.'},decision:(a,t)=>`Current decision: ${a} · ${t}`,actions:{SAVE_SELECTION:'Draft saved',CONFIRM:'Confirmed',REOPEN:'Reopened'},none_selected:'Select a stop on the map or in the list below to start.',checks:'Route checks',check:{NOT_CHECKED:'Not checked',QUEUED:'Queued',RUNNING:'Running',PASSED:'Passed',CONFLICT:'Problem found',FAILED:'Check failed',STALE:'Needs recheck'},not_current:'(not for the current input)',recheck:'Recheck',recheck_queued:'Recheck queued.',issues:'Issues',accept:'Accept difference',accept_hint:'Record what you checked; the system does not decide whether the route book or the map is off, and never moves a stop',accepted:'Accepted',incomplete:'A road is driven more than once and cannot be split; distance check incomplete',dist:r=>`${r.road||'Whole segment'}: route book ${(r.distance_raw||[]).join(' + ')} (${r.expected_m} m) · map ${r.matched_m} m · difference ${r.deviation_m} m (printed precision ±${+r.tolerance_m.toPrecision(3)} m, for reference)`,kinds:{MULTI_CANDIDATE:'Several candidate positions',UNLOCATED:'Not located',SOURCE_MISMATCH:'Route book is internally inconsistent',DISTANCE_MISMATCH:'Distance to be reviewed (roads, order and directions match)',MISSING_ROAD:'Point not on the route-book road, or road missing',DISCONNECTED:'No path following route-book roads, directions and turns',U_TURN:'Route book contains a U-turn',CHECK_NOT_IMPLEMENTED:'Turn restrictions and vehicle dimensions not verified',BASELINE_CHANGED:'Anchor changed; confirm again'},segment:(a,b)=>`${a} → ${b}`,not_approval:'Confirming a point does not approve the route.'},
 fr:{title:'Vérification des points',progress:(a,b,n)=>`${a}/${b} points confirmés · ${n} problèmes ouverts`,state:{UNLOCATED:'Non localisé',HAS_CANDIDATES:'Candidats',PENDING_REVIEW:'Choisi, non confirmé',CONFIRMED:'Confirmé'},role:'Rôle du point',roles:{STOP:'Arrêt',TURN:'Point de virage',SCHOOL_ENTRY:'Entrée de l’école',SCHOOL_EXIT:'Sortie de l’école',SCHOOL_STOP:'Arrêt à l’école'},raw:'Texte du document',before:'Avant ce point',after:'Après ce point',candidates:'Positions candidates',reference:'Référence cartographique, comparaison seulement',rederived:'Recalculé après changement d’ancrage',old:'Ancien candidat',manual:'Position manuelle',place:'Placer ou glisser sur la carte',placing:'Cliquez sur la carte pour placer ; glissez le repère pour ajuster',stop_place:'Terminer',lat:'Latitude',lon:'Longitude',basis:'Justification',basis_hint:'Obligatoire pour une position manuelle, une référence, un choix parmi plusieurs candidats, un changement de rôle ou une réouverture',save:'Enregistrer le brouillon (non confirmé)',confirm:'Confirmer et enregistrer ce point',reopen:'Rouvrir ce point',saving:'Enregistrement…',saved:r=>`Enregistré (révision ${r}). Les tronçons concernés seront revérifiés.`,saved_plain:r=>`Enregistré (révision ${r}).`,conflict:'Ce brouillon a été modifié ailleurs ; la dernière version a été chargée. Votre choix local est conservé ; vérifiez puis enregistrez.',failed:'Échec de l’enregistrement. Réessayez.',errors:{basis_required:'Indiquez une justification.',position_source_required:'Choisissez un candidat ou placez une position.',invalid_position:'Coordonnées invalides.',candidate_mismatch:'Ce candidat appartient à un autre point.',version_frozen:'Cette version est figée.'},decision:(a,t)=>`Décision actuelle : ${a} · ${t}`,actions:{SAVE_SELECTION:'Brouillon',CONFIRM:'Confirmé',REOPEN:'Rouvert'},none_selected:'Choisissez un arrêt sur la carte ou dans la liste.',checks:'Vérifications du trajet',check:{NOT_CHECKED:'Non vérifié',QUEUED:'En file',RUNNING:'En cours',PASSED:'Réussi',CONFLICT:'Problème',FAILED:'Échec',STALE:'À revérifier'},not_current:'(pas pour l’entrée actuelle)',recheck:'Revérifier',recheck_queued:'Revérification en file.',issues:'Problèmes',accept:'Accepter l’écart',accept_hint:'Indiquez ce que vous avez vérifié ; le système ne décide pas si l’écart vient du document ou de la carte et ne déplace aucun arrêt',accepted:'Accepté',incomplete:'Rue parcourue plusieurs fois, impossible à séparer ; vérification des distances incomplète',dist:r=>`${r.road||'Tronçon entier'} : document ${(r.distance_raw||[]).join(' + ')} (${r.expected_m} m) · carte ${r.matched_m} m · écart ${r.deviation_m} m (précision affichée ±${+r.tolerance_m.toPrecision(3)} m, pour référence)`,kinds:{MULTI_CANDIDATE:'Plusieurs positions possibles',UNLOCATED:'Non localisé',SOURCE_MISMATCH:'Document incohérent',DISTANCE_MISMATCH:'Distance à vérifier (rues, ordre et directions conformes)',MISSING_ROAD:'Point hors de la rue du document ou rue manquante',DISCONNECTED:'Aucun chemin selon les rues, directions et virages',U_TURN:'Demi-tour dans le document',CHECK_NOT_IMPLEMENTED:'Restrictions de virage et dimensions non vérifiées',BASELINE_CHANGED:'Ancrage modifié ; confirmer de nouveau'},segment:(a,b)=>`${a} → ${b}`,not_approval:'Confirmer un point n’approuve pas le trajet.'}
};
const ROLES=['STOP','TURN','SCHOOL_ENTRY','SCHOOL_EXIT','SCHOOL_STOP'];
const review={selected:null,edit:null,placing:false,message:'',messageError:false,keys:{}};
function reviewNode(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function editFor(stop){
 // Local, unsaved choice for the selected point: starts from the server state.
 if(review.edit&&review.edit.point_id===stop.point_id)return review.edit;
 review.edit={point_id:stop.point_id,candidate_id:stop.selected_candidate_id||null,manual:null,role:stop.role||'STOP',basis:''};
 if(!stop.selected_candidate_id&&stop.location_state!=='UNLOCATED'&&stop.map?.coordinates&&stop.decision)review.edit.manual=stop.map.coordinates.slice();
 return review.edit;
}
function reviewMarks(view,ctx){
 const stop=view.run.stops.find(s=>s.point_id===review.selected);if(!stop)return {marks:[],picking:false,onPick(){}};
 const edit=editFor(stop),marks=[];
 for(const c of stop.candidates)marks.push({coordinates:c.coordinates,label:c.reference_only?'ref':c.label||String(stop.seq),kind:c.reference_only?'reference':'candidate',selected:edit.candidate_id===c.id&&!edit.manual,title:c.label,onSelect(){edit.candidate_id=c.id;edit.manual=null;ctx.refresh();}});
 if(edit.manual)marks.push({coordinates:edit.manual,label:'✎',kind:'draft',selected:true,title:reviewWords[ctx.lang].manual});
 return {marks,picking:review.placing,locations:[],onPick(p){edit.manual=[Number(p[0].toFixed(7)),Number(p[1].toFixed(7))];edit.candidate_id=null;ctx.refresh();}};
}
async function reviewSave(view,ctx,stop,action){
 const W=reviewWords[ctx.lang],edit=editFor(stop),body={action,basis:{text:edit.basis}};
 if(action!=='REOPEN'){if(edit.manual)body.manual_position={longitude:edit.manual[0],latitude:edit.manual[1]};else if(edit.candidate_id)body.candidate_id=edit.candidate_id;}
 if(edit.role!==stop.role)body.role=edit.role;
 const signature=JSON.stringify(body);
 // Reuse the key only for a retry of the identical request.
 if(review.keys[stop.point_id]?.signature!==signature)review.keys[stop.point_id]={signature,key:crypto.randomUUID()};
 review.message=W.saving;review.messageError=null;ctx.refresh();
 try{const res=await fetch(`../api/versions/${encodeURIComponent(ctx.versionId)}/points/${encodeURIComponent(stop.point_id)}`,{method:'PATCH',headers:{'Content-Type':'application/json','If-Match':`"${view.version.draft_revision}"`,'Idempotency-Key':review.keys[stop.point_id].key},body:signature});
  const data=await res.json().catch(()=>({}));
  if(res.status===412){delete review.keys[stop.point_id];const keep=review.edit;await ctx.reload();review.edit=keep;review.message=W.conflict;review.messageError=true;ctx.refresh();return;}
  if(!res.ok){review.message=W.errors[data.error]||W.failed;review.messageError=true;if(res.status!==422)delete review.keys[stop.point_id];ctx.refresh();return;}
  delete review.keys[stop.point_id];review.edit=null;review.placing=false;
  await ctx.reload();review.message=data.recheck_job_id?W.saved(data.draft_revision):W.saved_plain(data.draft_revision);review.messageError=false;ctx.refresh();ctx.watchChecks();
 }catch(error){review.message=W.failed;review.messageError=true;ctx.refresh();}
}
async function reviewPost(ctx,view,url,body){
 const res=await fetch(url,{method:'POST',headers:{'Content-Type':'application/json','If-Match':`"${view.version.draft_revision}"`,'Idempotency-Key':crypto.randomUUID()},body:JSON.stringify(body||{})});
 return [res,await res.json().catch(()=>({}))];
}
function stepText(step){return [step.time,step.action,step.road,step.dir,step.dist].filter(Boolean).join(' · ');}
function renderReview(view,ctx){
 const W=reviewWords[ctx.lang],panel=reviewNode('section',undefined,'review-panel');panel.setAttribute('aria-label',W.title);
 const stops=view.run.stops,open=view.issues.filter(i=>i.state==='OPEN');
 panel.append(reviewNode('h2',W.title),reviewNode('p',W.progress(stops.filter(s=>s.location_state==='CONFIRMED').length,stops.length,open.length),'review-progress'),reviewNode('p',W.not_approval,'hint'));
 if(review.message){const m=reviewNode('p',review.message,review.messageError?'error':review.messageError===null?'hint':'review-ok');m.setAttribute('role','status');panel.append(m);}
 const list=reviewNode('div',undefined,'review-points');
 for(const s of stops){const b=reviewNode('button',`${s.seq}. ${s.name} · ${W.state[s.location_state]||s.location_state}`,`review-point state-${(s.location_state||'').toLowerCase()}${review.selected===s.point_id?' active':''}`);b.type='button';b.setAttribute('aria-pressed',String(review.selected===s.point_id));b.onclick=()=>{ctx.select(s.point_id);};list.append(b);}
 panel.append(list);
 const stop=stops.find(s=>s.point_id===review.selected);
 if(!stop)panel.append(reviewNode('p',W.none_selected,'hint'));
 else{
  const edit=editFor(stop),box=reviewNode('div',undefined,'review-detail');
  box.append(reviewNode('h3',`${stop.seq}. ${stop.name}`));
  if(stop.decision)box.append(reviewNode('p',W.decision(W.actions[stop.decision.action]||stop.decision.action,new Date(stop.decision.decided_at).toLocaleString())+(stop.decision.basis?` · ${stop.decision.basis}`:''),'hint'));
  const raw=reviewNode('div',undefined,'review-raw');raw.append(reviewNode('strong',W.raw),reviewNode('p',`${stop.time||''} ${stop.raw}`));
  const idx=view.run.steps.findIndex(st=>st.kind==='stop'&&st.seq===stop.seq);
  const prev=view.run.steps.slice(0,idx).reverse().find(st=>st.kind==='move'),next=view.run.steps.slice(idx+1).find(st=>st.kind==='move');
  if(prev)raw.append(reviewNode('p',`${W.before}: ${stepText(prev)}`,'hint'));if(next)raw.append(reviewNode('p',`${W.after}: ${stepText(next)}`,'hint'));
  box.append(raw);
  const roleLabel=reviewNode('label',W.role),role=reviewNode('select');for(const r of ROLES){const o=new Option(W.roles[r],r);role.append(o);}role.value=edit.role;role.onchange=()=>{edit.role=role.value;ctx.refresh();};roleLabel.append(role);box.append(roleLabel);
  const group=reviewNode('fieldset',undefined,'review-candidates');group.append(reviewNode('legend',W.candidates));
  const latest=Math.max(0,...stop.candidates.map(c=>c.input_revision||0));
  for(const c of stop.candidates){const label=reviewNode('label',undefined,'review-candidate'),input=reviewNode('input');input.type='radio';input.name='candidate';input.checked=edit.candidate_id===c.id&&!edit.manual;input.onchange=()=>{edit.candidate_id=c.id;edit.manual=null;ctx.refresh();};
   const tags=[c.reference_only?W.reference:'',c.rederived?W.rederived:'',(c.input_revision||0)<latest&&!c.reference_only?W.old:''].filter(Boolean).join(' · ');
   label.append(input,reviewNode('span',`${c.label||c.source_type} · ${c.coordinates[1].toFixed(6)}, ${c.coordinates[0].toFixed(6)}${tags?' · '+tags:''}`));group.append(label);}
  const manual=reviewNode('div',undefined,'review-manual');manual.append(reviewNode('strong',W.manual));
  if(ctx.canPlace){const place=reviewNode('button',review.placing?W.stop_place:W.place,'secondary');place.type='button';place.setAttribute('aria-pressed',String(review.placing));place.onclick=()=>{review.placing=!review.placing;ctx.refresh();};manual.append(place);if(review.placing)manual.append(reviewNode('p',W.placing,'hint'));}
  const lat=reviewNode('input'),lon=reviewNode('input');for(const [inp,label,i] of [[lat,W.lat,1],[lon,W.lon,0]]){inp.type='number';inp.step='0.000001';inp.setAttribute('aria-label',label);inp.placeholder=label;inp.value=edit.manual?edit.manual[i]:'';inp.onchange=()=>{const a=Number(lat.value),b=Number(lon.value);if(lat.value&&lon.value&&Number.isFinite(a)&&Number.isFinite(b)){edit.manual=[b,a];edit.candidate_id=null;ctx.refresh();}};manual.append(inp);}
  group.append(manual);box.append(group);
  const basisLabel=reviewNode('label',W.basis),basis=reviewNode('textarea');basis.rows=2;basis.value=edit.basis;basis.placeholder=W.basis_hint;basis.oninput=()=>{edit.basis=basis.value;};basisLabel.append(basis);box.append(basisLabel);
  const actions=reviewNode('div',undefined,'review-actions');
  const save=reviewNode('button',W.save,'secondary'),confirm=reviewNode('button',W.confirm,'primary');save.type=confirm.type='button';
  save.onclick=()=>reviewSave(view,ctx,stop,'SAVE_SELECTION');confirm.onclick=()=>reviewSave(view,ctx,stop,'CONFIRM');actions.append(save,confirm);
  if(stop.location_state==='CONFIRMED'||stop.location_state==='PENDING_REVIEW'){const reopen=reviewNode('button',W.reopen,'text-button');reopen.type='button';reopen.onclick=()=>reviewSave(view,ctx,stop,'REOPEN');actions.append(reopen);}
  box.append(actions);
  const mine=open.filter(i=>i.object_id===stop.point_id);if(mine.length){const ul=reviewNode('ul');for(const i of mine)ul.append(reviewNode('li',W.kinds[i.kind]||i.kind));box.append(ul);}
  panel.append(box);
 }
 // Route checks and issues that are not about one point's location.
 const checks=reviewNode('div',undefined,'review-checks');checks.append(reviewNode('h3',W.checks));
 const pointSeq=new Map(stops.map(s=>[s.point_id,s.seq]));
 for(const seg of view.run.map.segments){checks.append(reviewNode('p',`${W.segment(seg.from_stop,seg.to_stop)} · ${W.check[seg.check_state]||seg.check_state}${seg.check_state!=='NOT_CHECKED'&&seg.check_state!=='STALE'&&!seg.check_current?' '+W.not_current:''}`,`check-${(seg.check_state||'').toLowerCase()}`));}
 const recheck=reviewNode('button',W.recheck,'secondary');recheck.type='button';recheck.onclick=async()=>{const [res]=await reviewPost(ctx,view,`../api/versions/${encodeURIComponent(ctx.versionId)}/recheck`);review.message=res.ok?W.recheck_queued:W.failed;review.messageError=!res.ok;await ctx.reload();ctx.refresh();ctx.watchChecks();};checks.append(recheck);
 const others=view.issues.filter(i=>i.object_type!=='POINT'&&(i.state==='OPEN'||i.state==='ACCEPTED_WITH_BASIS'));
 if(others.length){checks.append(reviewNode('h3',W.issues));
  for(const i of others){const segment=view.run.map.segments.find(s=>s.id===i.object_id),row=reviewNode('div',undefined,'review-issue');
   row.append(reviewNode('p',`${segment?W.segment(segment.from_stop,segment.to_stop)+' · ':''}${W.kinds[i.kind]||i.kind}${i.detail?.route_book_m!=null&&!i.detail?.roads?` (${i.detail.route_book_m} m / ${i.detail.map_m} m)`:''}${i.detail?.incomplete?` · ${W.incomplete}`:''}${(i.detail?.roads||[]).map(r=>` · ${W.dist(r)}`).join('')}${i.state==='ACCEPTED_WITH_BASIS'?` · ${W.accepted}: ${i.basis}`:''}`));
   if(i.state==='OPEN'&&i.acceptable){const text=reviewNode('textarea');text.rows=2;text.placeholder=W.accept_hint;text.setAttribute('aria-label',W.accept_hint);const b=reviewNode('button',W.accept,'secondary');b.type='button';
    b.onclick=async()=>{const [res,data]=await reviewPost(ctx,view,`../api/versions/${encodeURIComponent(ctx.versionId)}/conflicts/${encodeURIComponent(i.id)}/accept`,{basis:{text:text.value}});review.message=res.ok?W.saved_plain(data.draft_revision):(W.errors[data.error]||W.failed);review.messageError=!res.ok;if(res.status===412)review.message=W.conflict;await ctx.reload();ctx.refresh();};
    row.append(text,b);}
   checks.append(row);}}
 panel.append(checks);
 void pointSeq;
 return panel;
}
window.pointReview={state:review,render:renderReview,marks:reviewMarks};
