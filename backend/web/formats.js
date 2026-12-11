'use strict';
// Format lab (docs/PARSER-PLUGINS.md 2.8). Import, try, check, enable and roll back format configs.
// Nothing here sends a sample or a config anywhere but this server; student names are never shown.
const words={
 zh:{upload:'上传路书',upload_hint:'Voyago 和 BusPlanner 格式已内置。上传路书 PDF 请前往上传页面；仅添加或修改解析格式时才需要 YAML。',h_time:'时刻',h_name:'站名',h_load:'人数',h_action:'动作',h_road:'道路',h_dir:'方向',h_dist:'距离',run_status:{needs_review:'解析成功，待人工核对',parse_failed:'结构解析失败'},col_version:'版本',col_state:'状态',col_samples:'样本',brand:'校车导航',library:'已保存 Run',title:'路书格式配置',description:'导入在系统外准备好的格式配置，用样本试跑、对照 PDF 核对，满足条件后启用。系统不会把样本或配置发送到外部服务。',import_title:'导入配置（新版本）',import_hint:'粘贴 YAML 或选择文件。导入只建立草稿，不会直接启用。',choose_yaml:'选择 YAML 文件',import:'导入为草稿',choose_pdf:'选择样本 PDF',run_trial:'试跑',close:'关闭',footer:'样本 PDF 只在本次试跑时处理，处理后删除；记录样本时只保存文件哈希和数量，不保存姓名、站点或道路。',
  loading:'正在加载…',failed:'无法加载，请刷新重试。',forbidden:'只有格式管理员可以使用这个页面。',storage_disabled:'服务器尚未启用保存功能。',
  in_effect:{builtin:'正在使用：内置配置',table:'正在使用：导入的版本',none:'未启用：上传这种格式会提示需要添加配置'},
  builtin:'内置配置（随代码发布）',version:n=>`第 ${n} 版`,state:{DRAFT:'草稿',TESTED:'已试跑核对',ENABLED:'已启用',RETIRED:'已停用'},
  samples:(a,b)=>`已核对样本 ${a}/${b}`,export:'导出 YAML',edit:'编辑为新版本',trial:'试跑样本',enable:'启用',rollback:'回滚到这一版',retire:'停用（恢复内置配置）',retire_plain:'停用',
  confirm_enable:'启用后，新的上传会用这一版解析。确定启用吗？',confirm_retire:'停用后，这种格式改用内置配置；没有内置配置的格式会提示“格式不支持”。确定停用吗？',
  imported:(v,f,e)=>e?`这份配置与 ${f} 第 ${v} 版完全相同，未新建版本。`:`已导入为 ${f} 第 ${v} 版（草稿）。下一步：用至少两份样本试跑并核对。`,
  config_invalid:'配置检查未通过：',config_required:'请先粘贴或选择 YAML。',
  trial_of:(f,v)=>`试跑：${f} ${v}`,running:'正在试跑…',detected:'识别：本配置认得这个文件',not_detected:'识别：本配置不认得这个文件',conflicts:l=>`其他配置也认得这个文件：${l.join('、')}（启用前必须修正识别条件）`,
  compare:(n,v)=>n?`与正在使用的配置（${v}）相比，有 ${n} 处结果不同：`:`与正在使用的配置（${v}）结果完全相同。`,
  run:'Run',status:'结果',stops:'站点',moves:'道路动作',students:'学生',checks:'交叉校验',issues:'解析问题',ok:'通过',bad:'未通过',
  stop_list:'站点（核对站号、时刻、站名、人数）',move_list:'道路动作（核对动作、道路、方向、距离）',trace:'逐行分类（学生行和未识别行只显示字形，不显示文字）',page:'页',kind:'分类',text:'内容',
  met:n=>`需接车 ${n}`,check_ok:'11 项交叉校验全部通过',check_bad:'交叉校验未通过：',
  confirm_label:'我已对照 PDF 原文逐项核对站点、道路动作、学生归属和备注，结果正确。',reason:'交叉校验未通过的原因（必填）',record:'记录这份样本',recorded:(s)=>`已记录。当前状态：${s}。`,
  not_ready:'还不能启用：需要至少两份不同的样本试跑通过并核对。',detection_conflict:'不能启用：合成回归样本的识别结果冲突。',config_not_draft:'只有草稿可以记录样本。',expired:'试跑结果已过期，请重新试跑。',reason_required:'交叉校验未通过时必须写明原因。',sample_structure_failed:'这份样本结构解析失败，不能记录。',sample_detection_failed:'这份样本识别失败或有冲突，不能记录。',
  unsupported_format:'这个文件不被本配置识别。',parse_failed:'试跑失败。',parse_timeout:'试跑超时。',pdf_required:'请选择 PDF 文件。',file_too_large:'文件超过 5 MB。',file_required:'请选择样本 PDF。',error:'操作失败，请重试。',
  kinds:{student:'学生',note:'备注',move:'道路动作',stop:'站点',continue_action:'动作续行',continue_stop:'站名续行',extra_time:'第二时刻',skip:'忽略',orphan:'无法归属',unclassified:'未识别',pre_run:'Run 之前的行',dropped:'页眉页脚（已去除）','line:header':'文件信息','line:run':'Run 信息','line:start_run':'Run 开始','line:skip':'忽略','line:legend':'图例','line:generated':'生成时间','line:run_note':'Run 备注（不显示内容）'}},
 en:{upload:'Upload route book',upload_hint:'Voyago and BusPlanner formats are built in. Upload your PDF on the upload page; YAML is only needed to add or change a parser format.',h_time:'Time',h_name:'Stop',h_load:'Load',h_action:'Action',h_road:'Road',h_dir:'Dir',h_dist:'Distance',run_status:{needs_review:'Parsed, to be checked',parse_failed:'Structure failed'},col_version:'Version',col_state:'State',col_samples:'Samples',brand:'School bus navigation',library:'Saved Runs',title:'Route book format configs',description:'Import format configs prepared outside the system, try them on samples, check against the PDF, and enable them once they qualify. Nothing is sent to outside services.',import_title:'Import a config (new version)',import_hint:'Paste YAML or choose a file. An import is only a draft; it is never enabled directly.',choose_yaml:'Choose a YAML file',import:'Import as draft',choose_pdf:'Choose a sample PDF',run_trial:'Try',close:'Close',footer:'Sample PDFs are processed only for the trial and deleted; a recorded sample keeps only the file hash and counts, never names, stops or roads.',
  loading:'Loading…',failed:'Could not load. Refresh to retry.',forbidden:'Only a format administrator can use this page.',storage_disabled:'Storage is not enabled on the server.',
  in_effect:{builtin:'In use: built-in config',table:'In use: an imported version',none:'Not enabled: uploads of this format ask for a config'},
  builtin:'Built-in config (ships with the code)',version:n=>`Version ${n}`,state:{DRAFT:'Draft',TESTED:'Tried and checked',ENABLED:'Enabled',RETIRED:'Retired'},
  samples:(a,b)=>`Checked samples ${a}/${b}`,export:'Export YAML',edit:'Edit as new version',trial:'Try a sample',enable:'Enable',rollback:'Roll back to this version',retire:'Retire (back to built-in)',retire_plain:'Retire',
  confirm_enable:'New uploads will be parsed with this version. Enable it?',confirm_retire:'This format goes back to its built-in config; a format with none will be refused as unsupported. Retire it?',
  imported:(v,f,e)=>e?`This config is identical to ${f} version ${v}; no new version was made.`:`Imported as ${f} version ${v} (draft). Next: try and check it on at least two samples.`,
  config_invalid:'Config check failed: ',config_required:'Paste or choose YAML first.',
  trial_of:(f,v)=>`Trial: ${f} ${v}`,running:'Trying…',detected:'Detection: this config recognises the file',not_detected:'Detection: this config does not recognise the file',conflicts:l=>`Other configs also claim this file: ${l.join(', ')} (fix detection before enabling)`,
  compare:(n,v)=>n?`Compared with the config in use (${v}), ${n} results differ:`:`Identical to the config in use (${v}).`,
  run:'Run',status:'Result',stops:'Stops',moves:'Moves',students:'Students',checks:'Cross-checks',issues:'Parser issues',ok:'pass',bad:'fail',
  stop_list:'Stops (check number, time, name, load)',move_list:'Moves (check action, road, direction, distance)',trace:'Line by line (student and unrecognised lines show shape only)',page:'Page',kind:'Kind',text:'Content',
  met:n=>`met at bus ${n}`,check_ok:'All 11 cross-checks pass',check_bad:'Cross-checks failed: ',
  confirm_label:'I have checked stops, moves, student assignment and notes against the PDF, and the result is right.',reason:'Why the cross-checks fail (required)',record:'Record this sample',recorded:(s)=>`Recorded. State: ${s}.`,
  not_ready:'Cannot enable yet: at least two different samples must be tried and checked.',detection_conflict:'Cannot enable: detection conflicts on the synthetic regression samples.',config_not_draft:'Samples can only be recorded for a draft.',expired:'The trial expired. Please try again.',reason_required:'Give a reason when cross-checks fail.',sample_structure_failed:'This sample failed structure parsing and cannot be recorded.',sample_detection_failed:'This sample was not recognised or is claimed by another config.',
  unsupported_format:'This config does not recognise the file.',parse_failed:'The trial failed.',parse_timeout:'The trial timed out.',pdf_required:'Choose a PDF file.',file_too_large:'The file is over 5 MB.',file_required:'Choose a sample PDF.',error:'Something went wrong. Please retry.',
  kinds:{student:'student',note:'note',move:'move',stop:'stop',continue_action:'action continued',continue_stop:'stop name continued',extra_time:'second time',skip:'ignored',orphan:'cannot be attached',unclassified:'unrecognised',pre_run:'before any Run',dropped:'header/footer (removed)','line:header':'file info','line:run':'Run info','line:start_run':'Run start','line:skip':'ignored','line:legend':'legend','line:generated':'generated','line:run_note':'Run comment (content hidden)'}}
};
let lang=localStorage.getItem('lang')==='en'?'en':'zh';
const $=s=>document.querySelector(s);
const W=()=>words[lang];
const el=(tag,text,cls)=>{const n=document.createElement(tag);if(text!=null)n.textContent=text;if(cls)n.className=cls;return n;};
const btn=(text,cls,fn)=>{const b=el('button',text,cls);b.type='button';b.onclick=fn;return b;};
let trialFor=null,lastTrial=null;

async function api(path,opts={}){
  const res=await fetch('/school-nav/api/'+path,opts);
  let body={};try{body=await res.json();}catch{}
  if(!res.ok){const e=new Error(body.error||'error');e.body=body;throw e;}
  return body;
}
function message(error){
  const w=W(),code=error.message;
  if(code==='config_invalid')return w.config_invalid+(error.body?.detail||'');
  return typeof w[code]==='string'?w[code]:w.error;
}
function status(text,bad){const s=$('#status');s.textContent=text||'';s.className=bad?'fmt-bad':'';}

function i18n(){
  document.documentElement.lang=lang==='zh'?'zh-CN':'en';
  document.querySelectorAll('[data-i18n]').forEach(n=>{const v=W()[n.dataset.i18n];if(typeof v==='string')n.textContent=v;});
  document.title=W().title;$('#language').value=lang;
}

async function load(){
  status(W().loading);
  try{const {formats}=await api('formats');status('');render(formats);}
  catch(e){status(e.message==='forbidden'||e.message==='storage_disabled'?W()[e.message]:W().failed,true);}
}

function render(formats){
  const w=W(),box=$('#formats');box.replaceChildren();
  for(const f of formats){
    const card=el('article',null,'fmt-card');
    card.append(el('h2',f.title||f.format_id),el('p',`${f.format_id} · ${w.in_effect[f.in_effect||'none']}`,'fmt-sub'));
    const table=el('table',null,'fmt-table'),head=el('tr');
    for(const h of [w.col_version,w.col_state,w.col_samples,''])head.append(el('th',h));
    table.append(head);
    if(f.builtin){
      const tr=el('tr');tr.dataset.config='builtin:'+f.format_id;
      const actions=el('td');actions.append(exportBtn('builtin:'+f.format_id),btn(w.edit,'secondary',()=>editAs('builtin:'+f.format_id)),btn(w.trial,'secondary',()=>openTrial('builtin:'+f.format_id,f.format_id,w.builtin)));
      tr.append(el('td',w.builtin),stateCell(f.builtin.effective?'ENABLED':null),el('td','—'),actions);table.append(tr);
    }
    for(const v of f.versions){
      const tr=el('tr');tr.dataset.config=v.id;
      const good=v.samples.filter(s=>s.detected&&!s.conflicts.length&&s.structure_ok&&(s.checks_ok||s.reason)).length;
      const actions=el('td');actions.append(exportBtn(v.id),btn(w.edit,'secondary',()=>editAs(v.id)));
      if(v.state==='DRAFT'||v.state==='TESTED')actions.append(btn(w.trial,'secondary',()=>openTrial(v.id,f.format_id,w.version(v.version))));
      if(v.state!=='ENABLED'&&v.ready)actions.append(btn(v.state==='RETIRED'?w.rollback:w.enable,'primary',()=>act(v.id,'enable',w.confirm_enable)));
      if(v.state==='ENABLED')actions.append(btn(f.builtin?w.retire:w.retire_plain,'secondary',()=>act(v.id,'retire',w.confirm_retire)));
      tr.append(el('td',w.version(v.version)),stateCell(v.state),el('td',w.samples(good,2)),actions);table.append(tr);
    }
    card.append(table);box.append(card);
  }
}
function stateCell(state){const td=el('td');if(state)td.append(el('span',W().state[state],'fmt-badge'+(state==='ENABLED'?' on':'')));return td;}
function exportBtn(id){const a=el('a',W().export,'secondary');a.href='/school-nav/api/formats/'+encodeURIComponent(id)+'/yaml';a.setAttribute('download','');return a;}
async function editAs(id){
  try{const res=await fetch('/school-nav/api/formats/'+encodeURIComponent(id)+'/yaml');if(!res.ok)throw new Error('error');$('#yaml').value=await res.text();$('#import-card').scrollIntoView();}
  catch{status(W().error,true);}
}
async function act(id,what,question){
  if(!confirm(question))return;
  try{await api(`formats/${encodeURIComponent(id)}/${what}`,{method:'POST'});await load();}
  catch(e){status(message(e),true);}
}

$('#yaml-file').onchange=async e=>{const f=e.target.files[0];if(f)$('#yaml').value=await f.text();};
$('#import').onclick=async()=>{
  const out=$('#import-result'),text=$('#yaml').value;out.hidden=false;out.className='fmt-msg';
  if(!text.trim()){out.textContent=W().config_required;out.classList.add('fmt-bad');return;}
  try{const r=await api('formats/import',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({yaml:text})});
    out.textContent=W().imported(r.version,r.format_id,r.existing);out.classList.add('fmt-ok');await load();}
  catch(e){out.textContent=message(e);out.classList.add('fmt-bad');}
};

function openTrial(id,formatId,label){
  trialFor=id;lastTrial=null;$('#trial-card').hidden=false;$('#trial-title').textContent=W().trial_of(formatId,label);
  $('#trial-out').replaceChildren();$('#pdf').value='';$('#trial-card').scrollIntoView();
}
$('#close-trial').onclick=()=>{$('#trial-card').hidden=true;trialFor=null;};
$('#run-trial').onclick=async()=>{
  const out=$('#trial-out'),file=$('#pdf').files[0];
  if(!file){out.replaceChildren(el('p',W().file_required,'fmt-bad'));return;}
  out.replaceChildren(el('p',W().running));
  const form=new FormData();form.append('file',file);
  try{lastTrial=await api(`formats/${encodeURIComponent(trialFor)}/trials`,{method:'POST',body:form});showTrial(lastTrial);}
  catch(e){out.replaceChildren(el('p',message(e),'fmt-bad'));}
};

function table(headers,rows){
  const t=el('table',null,'fmt-table'),h=el('tr');headers.forEach(x=>h.append(el('th',x)));t.append(h);
  for(const r of rows){const tr=el('tr');r.forEach(x=>tr.append(el('td',x==null?'':String(x))));t.append(tr);}return t;
}
function showTrial(tr){
  const w=W(),out=$('#trial-out');out.replaceChildren();
  out.append(el('p',tr.detected?w.detected:w.not_detected,tr.detected?'fmt-ok':'fmt-bad'));
  if(tr.conflicts.length)out.append(el('p',w.conflicts(tr.conflicts),'fmt-bad'));
  if(tr.compare){const fi=tr.compare.against;out.append(el('p',w.compare(tr.compare.changed,`${fi.format_id} ${fi.config_origin==='builtin'?w.builtin:w.version(fi.config_version)}`)));
    if(tr.compare.paths.length){const pre=el('pre',tr.compare.paths.join('\n'),'fmt-msg');out.append(pre);}}
  const result=tr.result||{};
  if(result.status==='failed'){out.append(el('p',message(new Error(result.error)),'fmt-bad'));}
  const runs=result.runs||[];
  out.append(table([w.run,w.status,w.stops,w.moves,w.students,w.checks,w.issues],runs.map(r=>[
    r.run,w.run_status[r.status]||r.status,r.stops?.length,(r.steps||[]).filter(s=>s.kind==='move').length,
    (r.stops||[]).reduce((n,s)=>n+(s.student_summary?.total||0),0),
    r.checks?(r.checks.ok?w.ok:w.bad+': '+r.checks.issues.join('; ')):'—',r.parser_issue_count??'—'])));
  for(const r of runs){
    out.append(el('h3',`${r.run} · ${w.stop_list}`));
    out.append(table(['#',w.h_time,w.h_name,w.h_load,w.students],(r.stops||[]).map(s=>{const m=s.student_summary?.met_at_bus||{};
      return [s.seq,[s.time,...(s.extra_times||[])].filter(Boolean).join(' / '),s.name+(s.crossing?' (C)':''),s.load,
      `${s.student_summary?.total||0}${(m.JK||m.SK||m.OTHER)?' · '+w.met(`JK ${m.JK} · SK ${m.SK} · ${m.OTHER}`):''}`];})));
    out.append(el('h3',`${r.run} · ${w.move_list}`));
    out.append(table(['#',w.h_time,w.h_action,w.h_road,w.h_dir,w.h_dist],(r.steps||[]).filter(s=>s.kind==='move').map((s,i)=>[i+1,s.time,s.action,s.road,s.dir,s.dist])));
  }
  out.append(el('h3',w.trace));
  const wrap=el('div',null,'fmt-trace');wrap.append(table([w.page,w.kind,w.text],tr.trace.map(t=>[t.page,w.kinds[t.kind]||t.kind,t.text])));out.append(wrap);
  if(!trialFor.startsWith('builtin:'))out.append(confirmBox(tr));
}
function confirmBox(tr){
  const w=W(),box=el('div',null,'fmt-confirm'),label=el('label'),check=el('input');check.type='checkbox';check.id='checked';
  label.append(check,el('span',w.confirm_label));box.append(label);
  const ok=tr.summary.checks_ok;let reason=null;
  box.append(el('p',ok?w.check_ok:w.check_bad,ok?'fmt-ok':'fmt-bad'));
  if(!ok){reason=el('textarea');reason.rows=3;reason.setAttribute('aria-label',w.reason);reason.placeholder=w.reason;box.append(reason);}
  const msg=el('p');
  const record=btn(w.record,'primary',async()=>{
    try{const r=await api(`formats/${encodeURIComponent(trialFor)}/trials/${encodeURIComponent(tr.trial_id)}/confirm`,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({reason:reason?reason.value:''})});
      msg.textContent=w.recorded(w.state[r.state]);msg.className='fmt-ok';record.disabled=true;await load();}
    catch(e){msg.textContent=message(e);msg.className='fmt-bad';}
  });
  record.disabled=true;check.onchange=()=>{record.disabled=!check.checked;};
  const actions=el('div',null,'fmt-actions');actions.append(record);box.append(actions,msg);return box;
}

$('#language').onchange=e=>{lang=e.target.value;localStorage.setItem('lang',lang);i18n();load();if(lastTrial)showTrial(lastTrial);};
$('#logout').onclick=async()=>{await fetch('/school-nav/api/logout',{method:'POST'}).catch(()=>{});location.href='/school-nav/login';};
i18n();load();
