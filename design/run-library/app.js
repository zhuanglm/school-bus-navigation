'use strict';
// Deliberately isolated design data. No network, database, student records or storage.
const runs=[
 {id:'ISA.001',school:'ISA',name:'St. Isabel',shift:'早班',time:'07:30–08:20',state:'active',stops:7,confirmed:7,vehicle:'Big Yellow',save:'12 月 7 日 09:18',order:4},
 {id:'ISA.101',school:'ISA',name:'St. Isabel',shift:'晚班',time:'14:30–15:20',state:'draft',stops:7,confirmed:5,vehicle:'Big Yellow',save:'12 月 7 日 09:05',order:3},
 {id:'WCR.005',school:'WCR',name:'West Carleton',shift:'早班',time:'06:55–08:15',state:'active',stops:19,confirmed:19,vehicle:'Big Yellow',save:'12 月 6 日 18:42',order:2},
 {id:'WCR.105',school:'WCR',name:'West Carleton',shift:'晚班',time:'14:15–15:35',state:'future',stops:19,confirmed:19,vehicle:'Minibus',save:'12 月 6 日 17:26',order:1}
];
const statusNames={active:'当前生效',draft:'待确认',future:'尚未生效'};
const $=s=>document.querySelector(s);let filter='all',opener=null;
const icon='<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="6" cy="5" r="2"/><circle cx="18" cy="19" r="2"/><path d="M6 7v5h12v5"/></svg>';
function node(tag,text,cls){const e=document.createElement(tag);if(text!==undefined)e.textContent=text;if(cls)e.className=cls;return e;}
function action(label,mode,run,cls){const b=node('button',label,cls);b.type='button';b.onclick=()=>openRun(run,mode,b);return b;}
function render(){
 const query=$('#search').value.trim().toLowerCase(),school=$('#school').value;
 const list=runs.filter(r=>(filter==='all'||r.state===filter)&&(school==='all'||r.school===school)&&`${r.id} ${r.name} ${r.school} V35`.toLowerCase().includes(query)).sort((a,b)=>$('#sort').value==='code'?a.id.localeCompare(b.id):b.order-a.order);
 const root=$('#runs');root.replaceChildren();$('#empty').hidden=!!list.length;$('#count').textContent=`${list.length} 个 Run`;
 for(const r of list){const card=node('article',undefined,'run-card');card.setAttribute('aria-label',`${r.id} ${statusNames[r.state]}`);
  const head=node('div',undefined,'card-head'),left=node('div'),title=node('div',undefined,'run-title'),glyph=node('span',undefined,'run-icon');glyph.innerHTML=icon;title.append(glyph,node('h2',r.id));left.append(title,node('p',`${r.name} · ${r.school}`,'school-name'));
  const badge=node('span',undefined,`status-badge status-${r.state}`);badge.append(node('i',undefined,`dot ${r.state==='active'?'teal':r.state==='draft'?'amber':'blue'}`),document.createTextNode(statusNames[r.state]));head.append(left,badge);
  const meta=node('div',undefined,'card-meta');meta.append(node('span',r.shift,'shift'),node('span',r.time),node('span',undefined,'meta-divider'),node('span',`${r.stops} 站`),node('span',undefined,'meta-divider'),node('span',r.vehicle));
  const context=node('div',undefined,'context');context.append(node('span','主线路 V35'));
  if(r.state==='draft'){const progress=node('div',undefined,'progress'),bar=node('span',undefined,'progress-bar'),fill=node('span');fill.style.width=`${r.confirmed/r.stops*100}%`;bar.append(fill);progress.append(bar,node('span',`${r.confirmed}/${r.stops} 点已确认`));context.append(progress);}
  else context.append(node('span',r.state==='future'?'计划 12 月 14 日生效 · 需人工启用':'全部路点已确认',r.state==='future'?'future-date':''));
  const foot=node('div',undefined,'card-footer'),saved=node('span','最近保存','saved-at');saved.append(node('strong',r.save));const buttons=node('div',undefined,'card-actions');
  if(r.state==='draft'){buttons.append(action('查看','view',r,'text-button'),action('继续审核 →','review',r,'primary'));}
  else{buttons.append(action('编辑','edit',r,'text-button'),action('查看路线 →','view',r,'secondary'));}
  foot.append(saved,buttons);card.append(head,meta,context,foot);root.append(card);
 }
}
const schematic='<div class="mock-map"><span class="map-caption">路线地图区域 · 示意，非真实路线</span><svg viewBox="0 0 500 205" aria-hidden="true"><g fill="none" stroke="#dae5e8" stroke-width="7"><path d="M0 60H500M0 150H500M95 0V205M390 0V205M205 0V205M300 0V205"/></g><path d="M95 150V60H205V150H300V60H390" fill="none" stroke="#188d8e" stroke-width="5" stroke-linejoin="round"/><g fill="#fff" stroke="#188d8e" stroke-width="3"><circle cx="95" cy="150" r="8"/><circle cx="205" cy="60" r="8"/><circle cx="300" cy="150" r="8"/><circle cx="390" cy="60" r="8"/></g></svg></div>';
function openRun(r,mode,button){opener=button;$('#detail-title').textContent=r.id;$('#detail-mode').textContent=mode==='view'?'路线查看':mode==='review'?'继续审核':'编辑路线 · 修订草稿';const body=node('div',undefined,'detail-body');body.append(node('p',`${r.name} · V35 · ${r.shift} · ${statusNames[r.state]}`,'detail-sub'));
 if(mode==='edit')body.append(node('p','正式使用时，编辑会建立一份新的修订草稿。原有生效版本保持不变。此处仅预览入口，不创建草稿。','review-note'));
 if(r.state==='future')body.append(node('p','此版本尚未生效。到达生效日期后仍需人工确认启用，不会自动切换。','review-note'));
 const map=node('div');map.innerHTML=schematic;body.append(map);const stats=node('div',undefined,'detail-stats');for(const [label,value] of [['站点',`${r.stops} 个`],['车型',r.vehicle],['路点确认',`${r.confirmed}/${r.stops}`]]){const cell=node('div');cell.append(node('span',label),node('strong',value));stats.append(cell);}body.append(stats);
 if(mode==='review'){body.append(node('p','从待确认点继续：打开对应路点，核对后确认。实际地图校准和保存功能另行实现。','review-note'));for(const [number,label] of [[6,'示例路口'],[7,'学校校内停靠点（示例）']]){const row=node('div',undefined,'point-row');row.append(node('span',`${number}. ${label}`),node('small','待确认'));body.append(row);}}
 $('#detail-content').replaceChildren(body);$('#detail').showModal();
}
function closeDetail(){$('#detail').close();if(opener?.isConnected)opener.focus();}
$('#close').onclick=closeDetail;$('#close-bottom').onclick=closeDetail;
$('#search').addEventListener('input',render);$('#school').onchange=render;$('#sort').onchange=render;
for(const b of document.querySelectorAll('[data-filter]'))b.onclick=()=>{filter=b.dataset.filter;for(const tab of document.querySelectorAll('[data-filter]'))tab.setAttribute('aria-selected',String(tab===b));render();};
$('#clear').onclick=()=>{$('#search').value='';$('#school').value='all';filter='all';for(const tab of document.querySelectorAll('[data-filter]'))tab.setAttribute('aria-selected',String(tab.dataset.filter==='all'));render();};
$('#upload').onclick=()=>$('#upload-dialog').showModal();$('#close-upload').onclick=()=>$('#upload-dialog').close();
for(const dialog of document.querySelectorAll('dialog'))dialog.addEventListener('click',e=>{if(e.target===dialog){const rect=dialog.getBoundingClientRect();if(e.clientX<rect.left||e.clientX>rect.right||e.clientY<rect.top||e.clientY>rect.bottom)dialog.close();}});
render();
