(function(){
'use strict';
const $=id=>document.getElementById(id);
let inspected=null,last=null,busy=false,revision=0;
const roles={train:'训练',calibration:'校准',validation:'开发验证',final:'最终留出'};
function setStatus(id,msg,error=false){$(id).textContent=msg;$(id).classList.toggle('dd-error',error);}
function enc(s){const bytes=new TextEncoder().encode(s);let b='';for(let i=0;i<bytes.length;i+=8192)b+=String.fromCharCode(...bytes.subarray(i,i+8192));return btoa(b);}
async function api(url,opts={}){
  const res=await fetch(url,{credentials:'same-origin',cache:'no-store',...opts});
  if(res.status===401){window.top.location.href='/';throw new Error('会话已过期');}
  const data=await res.json();if(!res.ok)throw new Error(data.error||'请求失败');return data;
}
function options(){return {encoding:$('encoding').value,delimiter:$('delimiter').value==='tab'?'\t':$('delimiter').value,sheet:$('sheet').value||null};}
async function upload(op,metadata){
  const f=$('file').files[0];if(!f)throw new Error('请选择遥测文件');
  if(f.size>8000000||f.size===0)throw new Error('文件必须在 1 字节至 8 MB 以内');
  return api('/api/v2/diagnostic-design/'+op,{method:'POST',headers:{'Content-Type':'application/octet-stream','X-AAS-Design-Metadata':enc(JSON.stringify({filename:f.name,...metadata}))},body:f});
}
function invalidate(){revision+=1;last=null;$('auditPanel').hidden=true;$('normalConfirmed').checked=false;$('freeze').disabled=true;$('step3').classList.remove('active');}
function reset(){inspected=null;invalidate();$('config').hidden=true;$('preview').hidden=true;$('step2').classList.remove('active');}
function select(sel,items,blank){sel.replaceChildren();if(blank){const x=document.createElement('option');x.value='';x.textContent=blank;sel.append(x);}
  items.forEach(n=>{const x=document.createElement('option');x.value=n;x.textContent=n;sel.append(x);});}
function cell(tr,v){const td=document.createElement('td');td.textContent=String(v??'—');tr.append(td);return td;}
function renderInspect(data){
  const names=data.columns.map(x=>x.name);
  select($('timeColumn'),names,'请选择时间列');if(data.time_candidates.length)$('timeColumn').value=data.time_candidates[0];
  $('timeMode').value=$('timeColumn').value.toLowerCase().endsWith('_ms')?'milliseconds':/timestamp|utc|时间戳/i.test($('timeColumn').value)?'iso8601':'seconds';$('timezoneWrap').hidden=$('timeMode').value!=='iso8601';
  select($('labelColumn'),names,'无标签 / 不使用');if(data.label_candidates.length===1)$('labelColumn').value=data.label_candidates[0];
  select($('contextColumn'),names,'未提供工况列');
  $('channels').replaceChildren();
  data.columns.forEach(c=>{
    const tr=document.createElement('tr'),check=document.createElement('input');check.type='checkbox';check.dataset.name=c.name;check.setAttribute('aria-label','选择 '+c.name);check.disabled=!c.suggested_observation;cell(tr,'').append(check);cell(tr,c.name);cell(tr,c.finite);cell(tr,c.missing+' / '+c.non_numeric);
    const unit=document.createElement('input');unit.value='未知';unit.maxLength=40;unit.setAttribute('aria-label',c.name+' 单位');unit.dataset.unitFor=c.name;cell(tr,'').append(unit);$('channels').append(tr);
  });
  $('relationKind').value='';$('relationFields').hidden=true;$('relationConfirmed').checked=false;
  updateChannelAvailability();updateRelationChoices();
  const table=$('previewTable');table.replaceChildren();const head=document.createElement('thead'),hr=document.createElement('tr');names.forEach(n=>{const th=document.createElement('th');th.textContent=n;hr.append(th);});head.append(hr);table.append(head);const body=document.createElement('tbody');data.preview.forEach(row=>{const tr=document.createElement('tr');names.forEach(n=>cell(tr,row[n]));body.append(tr);});table.append(body);
  $('preview').hidden=false;$('config').hidden=false;$('step2').classList.add('active');
  const fmt=data.format.format==='csv'?data.format.encoding+' · '+(data.format.delimiter==='\t'?'Tab':data.format.delimiter):'工作表 '+data.format.sheet;
  setStatus('fileStatus',data.rows+' 行 · '+names.length+' 列 · '+fmt+'。请核对预览与参量。');
}
function updateChannelAvailability(){
  if(!inspected||!inspected.columns)return;
  const excluded=[$('timeColumn').value,$('labelColumn').value,$('contextColumn').value];
  [...$('channels').querySelectorAll('input[type=checkbox]')].forEach(c=>{
    c.disabled=excluded.includes(c.dataset.name)||!inspected.columns.find(x=>x.name===c.dataset.name).suggested_observation;
    if(c.disabled)c.checked=false;
  });
}
function updateRelationChoices(){
  const names=[...$('channels').querySelectorAll('input[type=checkbox]:checked')].filter(x=>!x.disabled).map(x=>x.dataset.name);
  ['relationDriver','relationResponse'].forEach(id=>{const old=$(id).value;select($(id),names,'请选择参量');if(names.includes(old))$(id).value=old;});
  $('relationConfirmed').checked=false;
}
function refreshRelation(){
  const k=$('relationKind').value;$('relationFields').hidden=!k;$('relationConfirmed').checked=false;
  $('relationExplanation').textContent=k==='tracking_difference'?'系统以“测量减去指令”的误差替代响应参量；二者工程单位必须相同。':'系统在每个已覆盖工况中，用正常训练数据拟合响应与输入之间的线性参考。关系过弱或输入超出训练范围时不判定。';
}
$('relationKind').addEventListener('change',refreshRelation);
['relationDriver','relationResponse'].forEach(id=>$(id).addEventListener('change',()=>{$('relationConfirmed').checked=false;}));
$('channels').addEventListener('change',updateRelationChoices);
function config(){
  const observations=[...$('channels').querySelectorAll('input[type=checkbox]:checked')].map(c=>({name:c.dataset.name,unit:[...$('channels').querySelectorAll('[data-unit-for]')].find(u=>u.dataset.unitFor===c.dataset.name).value.trim()}));
  if(!observations.length)throw new Error('请至少选择一个检测时可观测的数值参量');
  const relation=$('relationKind').value?{kind:$('relationKind').value,driver:$('relationDriver').value,response:$('relationResponse').value,confirmed:$('relationConfirmed').checked}:null;
  if(relation&&(!relation.confirmed||!relation.driver||!relation.response||relation.driver===relation.response))throw new Error('请选择不同的输入、响应参量并确认关系');
  return {relation,equipment:$('equipment').value,goal:$('goal').value,mechanism:$('mechanism').value,time_column:$('timeColumn').value,time_mode:$('timeMode').value,timezone:$('timezone').value.trim(),label_column:$('labelColumn').value,context_column:$('contextColumn').value,observations,embargo_seconds:Number($('embargo').value),observable_confirmed:$('observable').checked};
}
function renderAudit(data){
  const p=data.plan;$('auditPanel').hidden=false;$('step3').classList.add('active');$('roleRows').replaceChildren();
  p.role_rows.forEach(r=>{const tr=document.createElement('tr');cell(tr,roles[r.role]);cell(tr,r.rows);cell(tr,(r.start_time??'—')+' ～ '+(r.end_time??'—'));cell(tr,r.normal+' / '+r.abnormal+' / '+r.unknown);cell(tr,r.embargo_excluded);$('roleRows').append(tr);});
  $('messages').replaceChildren();p.blockers.forEach(t=>{const x=document.createElement('p');x.className='dd-message dd-error';x.textContent=t;$('messages').append(x);});p.warnings.forEach(t=>{const x=document.createElement('p');x.className='dd-message';x.textContent=t;$('messages').append(x);});
  setStatus('auditSummary',(p.blockers.length?'暂不可冻结：':'数据检查通过，等待人工确认：')+' 采样间隔中位数 '+p.sampling_interval_s.median.toPrecision(4)+' 秒；隔离排除 '+p.excluded_embargo_rows+' 行。',!!p.blockers.length);
  $('normalConfirmed').checked=false;$('freeze').disabled=true;setStatus('freezeStatus','');
}
$('file').addEventListener('change',()=>{reset();$('sheetWrap').hidden=true;$('sheet').replaceChildren();$('csvOptions').hidden=!$('file').files[0]||!$('file').files[0].name.toLowerCase().endsWith('.csv');$('inspect').disabled=!$('file').files[0];setStatus('fileStatus','请点击检查文件。');});
['encoding','delimiter','sheet'].forEach(id=>$(id).addEventListener('change',()=>{reset();setStatus('fileStatus','格式已修改，请重新检查文件。');}));
$('inspect').addEventListener('click',async()=>{if(busy)return;busy=true;$('inspect').disabled=true;reset();const version=revision;setStatus('fileStatus','正在读取原始文件…');try{
  const d=await upload('inspect',{format:options()});if(version!==revision)return;
  if(d.status==='SELECT_SHEET'){$('sheetWrap').hidden=false;select($('sheet'),d.format.sheets,'请选择工作表');setStatus('fileStatus','工作簿含多个工作表，请选择后重新检查。');}
  else{inspected=d;if(d.format.format==='xlsx'){$('sheetWrap').hidden=false;select($('sheet'),d.format.sheets);$('sheet').value=d.format.sheet;}else{$('encoding').value=d.format.encoding;$('delimiter').value=d.format.delimiter==='\t'?'tab':d.format.delimiter;}renderInspect(d);}
}catch(e){if(version===revision)setStatus('fileStatus',e.message,true);}finally{busy=false;$('inspect').disabled=!$('file').files[0];}});
$('config').addEventListener('input',invalidate);
['timeColumn','labelColumn','contextColumn'].forEach(id=>$(id).addEventListener('change',()=>{updateChannelAvailability();updateRelationChoices();invalidate();}));
$('timeMode').addEventListener('change',()=>$('timezoneWrap').hidden=$('timeMode').value!=='iso8601');
$('config').addEventListener('submit',async e=>{e.preventDefault();if(busy||!inspected)return;busy=true;$('audit').disabled=true;invalidate();const version=revision;try{
  const metadata={format:inspected.format,source_sha256:inspected.source_sha256,config:config()};
  const r=await upload('audit',metadata);if(version!==revision)return;last={metadata,result:r};renderAudit(r);$('auditPanel').scrollIntoView({behavior:'smooth',block:'start'});
}catch(e){if(version!==revision)return;$('auditPanel').hidden=false;setStatus('auditSummary',e.message,true);$('roleRows').replaceChildren();$('messages').replaceChildren();}finally{busy=false;$('audit').disabled=false;}});
$('normalConfirmed').addEventListener('change',()=>{$('freeze').disabled=busy||!last||last.result.status!=='REVIEW_REQUIRED'||!$('normalConfirmed').checked;});
$('freeze').addEventListener('click',async()=>{if(busy||!last||!$('normalConfirmed').checked)return;busy=true;$('freeze').disabled=true;const version=revision;const frozenMetadata={...last.metadata,plan_sha256:last.result.plan_sha256,normal_confirmed:true};setStatus('freezeStatus','正在核对哈希并保存…');try{
  const r=await upload('freeze',frozenMetadata);if(version===revision)setStatus('freezeStatus','已冻结。项目编号：'+r.id+'。尚未训练模型。');await refresh();showProject(r);
}catch(e){if(version===revision)setStatus('freezeStatus',e.message,true);}finally{busy=false;$('freeze').disabled=!last||last.result.status!=='REVIEW_REQUIRED'||!$('normalConfirmed').checked;}});
function showProject(r){const p=r.plan;const div=$('savedDetail');div.hidden=false;div.replaceChildren();const h=document.createElement('h3');h.textContent=p.config.equipment+' · 已冻结数据方案';div.append(h);const info=document.createElement('p');info.textContent='项目 '+r.id+' · '+p.source.filename+' · '+p.source_rows+' 行；尚未训练。';div.append(info);
  const text=document.createElement('pre');text.textContent='检测需求：'+p.config.goal+'\n设备机理：'+p.config.mechanism+'\n时间隔离：'+p.config.embargo_seconds+' 秒\n'+p.role_rows.map(x=>roles[x.role]+'：'+x.rows+' 行，'+x.start_time+' ～ '+x.end_time).join('\n')+'\n机理关系：'+(p.config.relation?p.config.relation.response+' ← '+p.config.relation.driver:'仅数据驱动')+'\n源文件 SHA-256：'+p.source.sha256;div.append(text);if(window.AASDiagnosticRun)window.AASDiagnosticRun.open(r.id);}
async function refresh(){try{const r=await api('/api/v2/diagnostic-design/projects');$('projects').replaceChildren();if(!r.projects.length){$('projects').textContent='还没有设计项目。';return;}
  r.projects.forEach(p=>{const row=document.createElement('div');row.className='dd-project';const info=document.createElement('div');const name=document.createElement('strong');name.textContent=p.equipment;const sub=document.createElement('small');sub.textContent=p.filename+' · '+p.created_utc;info.append(name,sub);const open=document.createElement('button');open.textContent='查看';open.addEventListener('click',async()=>{try{showProject(await api('/api/v2/diagnostic-design/project?id='+encodeURIComponent(p.id)));}catch(e){setStatus('projects',e.message,true);}});const del=document.createElement('button');del.textContent='删除';del.addEventListener('click',async()=>{if(!confirm('删除此冻结方案？未被其他方案引用的原始文件也会删除。'))return;try{await api('/api/v2/diagnostic-design/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:p.id,confirm:true})});$('savedDetail').hidden=true;if(window.AASDiagnosticRun)window.AASDiagnosticRun.close();await refresh();}catch(e){setStatus('projects',e.message,true);}});row.append(info,open,del);$('projects').append(row);});
}catch(e){setStatus('projects',e.message,true);}}
$('refresh').addEventListener('click',refresh);refresh();
})();
