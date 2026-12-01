(function(){
'use strict';
const $=id=>document.getElementById(id);
let inspected=null,last=null,busy=false,revision=0;
let frozenRevision=null,leavingConfirmed=false;
let plannerConfig=null,plannerBusy=false,plannerProof=null,plannerResult=null,plannerEpoch=0;
let documentProof=null;
let mechanismPrefill=null,workbenchContext=null,requestedWorkbenchId=null,openedProjectEpoch=0;
function hasUnsavedDetection(){
  return $('file').files.length>0&&frozenRevision!==revision;
}
window.aasAllowProjectNavigation=()=>{
  if(hasUnsavedDetection()&&!window.confirm('当前检测方案尚未保存。离开后需要重新选择遥测文件并核对设置。继续离开？'))return false;
  leavingConfirmed=true;
  return true;
};
window.addEventListener('beforeunload',event=>{
  if(!leavingConfirmed&&hasUnsavedDetection()){
    event.preventDefault();
    event.returnValue='';
  }
});
window.addEventListener('pageshow',()=>{leavingConfirmed=false;});
function returnToProject(id){
  window.top.location.href='index.html#mechanism-workbench?project='+encodeURIComponent(id);
}
function sourceAddress(id,version){
  const address=new URL(location.href);
  address.searchParams.delete('source');
  address.searchParams.delete('revision');
  if(id){
    address.searchParams.set('source',id);
    address.searchParams.set('revision',String(version));
  }
  history.replaceState(null,'',address);
  if(window.parent!==window)window.parent.aasReplaceWorkspaceRoute?.('diagnostic-design'+address.search);
}
function verifyWorkbenchConfig(cfg){
  if(!requestedWorkbenchId)return;
  if(!workbenchContext?.applied)throw new Error('请先带入此项目的已审核参量，或取消交接以建立独立检测方案。');
  const d=workbenchContext.prefill;
  const fields=['equipment','goal','time_column','label_column','context_column'];
  if(fields.some(k=>cfg[k].trim()!==d[k])||cfg.mechanism.trim()!==d.mechanism_note||cfg.relation||
      cfg.observations.length!==d.observations.length||
      d.observations.some(o=>!cfg.observations.some(x=>x.name===o.name&&x.unit===o.unit))){
    throw new Error('设备、目标、参量、单位或机理关系已变化。请重新带入已审核参量，或取消交接以建立独立检测方案。');
  }
}
function updateTelemetryExample(project){
  const row=$('telemetryExampleRow'),link=$('telemetryExampleDownload'),help=$('telemetryExampleHelp');
  $('loadProjectTelemetry').hidden=true;
  $('caseFileHelp').open=project!==null;
  if(project===null){
    row.hidden=false;
    link.href='diagnostic-design-example.csv';link.download='diagnostic-design-example.csv';
    link.textContent='下载示例遥测';$('telemetryExampleKind').textContent='飞轮练习（合成数据）';
    help.textContent='飞轮练习使用 rw_speed（rpm）和 rw_temp（°C）。时间选 time_s，工况选 mode，异常标签选 label，隔离 2 秒。';
    return;
  }
  const input=project.draft_input;
  if(!mechanismExample.matches(input)){
    row.hidden=true;
    help.textContent='请选择本设备的遥测文件，核对时间列、测点名称和单位。';
    return;
  }
  row.hidden=false;
  $('loadProjectTelemetry').hidden=false;
  link.href='/api/v2/diagnostic-design/examples/project-telemetry.csv';link.download='project-telemetry.csv';
  link.textContent='下载本项目配套遥测';$('telemetryExampleKind').textContent='执行器练习（合成数据）';
  help.textContent='可直接载入配套遥测，或下载到本机。参量为 command_u（V）与 response_y（N）。'+
    (input.metadata.label_column==='label'?'已指定 label 作为异常标签，可用于比较误报和漏报。':'此版本没有指定异常标签。若要比较误报和漏报，请返回机理页填写 label，再次审核并保存。');
}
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
function invalidate(){
  revision++;
  last=null;
  $('auditPanel').hidden=true;
  $('normalConfirmed').checked=false;
  $('freeze').disabled=true;
  openedProjectEpoch++;
  if (!$('designRunPanel').hidden) window.AASDiagnosticRun.close();
  $('savedDetail').hidden=true;
}
function reset(){
  if(workbenchContext){workbenchContext.applied=false;mechanismPrefill=workbenchContext.prefill;}
  $('applyMechanismPrefill').disabled=true;clearPlanner();clearHypotheses();inspected=null;invalidate();$('config').hidden=true;$('preview').hidden=true;}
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
  $('preview').hidden=false;$('config').hidden=false;plannerButtons();$('applyMechanismPrefill').disabled=!mechanismPrefill;
  const fmt=data.format.format==='csv'?data.format.encoding+' · '+(data.format.delimiter==='\t'?'Tab':data.format.delimiter):'工作表 '+data.format.sheet;
  setStatus('draftFileInfo',$('file').files[0].name+' · '+data.rows+' 行 · '+names.length+' 列');
  setStatus('fileStatus',data.rows+' 行 · '+names.length+' 列 · '+fmt+'。请核对预览与参量。');
  if (!mechanismPrefill && !requestedWorkbenchId && window.AASDetectionTabs.current === 'import') {
    window.AASDetectionTabs.select('configure',true);
  }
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
function plannerMetadata(){
  const observations=[...$('channels').querySelectorAll('input[type=checkbox]:checked')].map(c=>({name:c.dataset.name,unit:[...$('channels').querySelectorAll('[data-unit-for]')].find(u=>u.dataset.unitFor===c.dataset.name).value.trim()}));
  if(!observations.length)throw new Error('请至少选择一个检测时可观测的数值参量');
  return {equipment:$('equipment').value,goal:$('goal').value,mechanism:$('mechanism').value,time_column:$('timeColumn').value,label_column:$('labelColumn').value,context_column:$('contextColumn').value,observations,observable_confirmed:$('observable').checked};
}
function config(){
  const meta=plannerMetadata();
  const relation=$('relationKind').value?{kind:$('relationKind').value,driver:$('relationDriver').value,response:$('relationResponse').value,confirmed:$('relationConfirmed').checked}:null;
  if(relation&&(!relation.confirmed||!relation.driver||!relation.response||relation.driver===relation.response))throw new Error('请选择不同的输入、响应参量并确认关系');
  const result={...meta,relation,time_mode:$('timeMode').value,timezone:$('timezone').value.trim(),embargo_seconds:Number($('embargo').value)};
  if(plannerProof&&relation)result.planner_approval=plannerProof;
  return result;
}
let documentEpoch=0;
function clearDocumentResults(){
  documentEpoch++;documentProof=null;$('documentResults').replaceChildren();$('documentStatus').textContent='';
}
for(const id of ['equipment','goal','documentText','documentAuthorized','timeColumn','labelColumn','contextColumn','observable']){

  $(id).addEventListener('input',clearDocumentResults);
}
$('documentSearch').addEventListener('click',async()=>{
  clearDocumentResults();
  const epoch=documentEpoch,button=$('documentSearch');
  const documentText=$('documentText').value,query=$('goal').value;
  if(!documentText.trim()||!query.trim()||!$('documentAuthorized').checked){
    setStatus('documentStatus','请填写检测需求和资料，并确认处理授权。',true);return;
  }
  button.disabled=true;
  setStatus('documentStatus','正在本机检索原文…');
  try{
    const result=await api('/api/v2/diagnostic-design/document-retrieval',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({document:documentText,query,authorized:true})});
    if(epoch!==documentEpoch)return;
    const target=$('documentResults');
    for(const hit of result.results){
      const card=document.createElement('div');card.className='dd-message';
      const title=document.createElement('strong');title.textContent='原文第 '+hit.context_paragraphs.join('–')+' 段；命中第 '+hit.paragraph+' 段';card.append(title);
      const quote=document.createElement('p');quote.style.whiteSpace='pre-wrap';quote.textContent=hit.text;card.append(quote);
      const hash=document.createElement('p');hash.className='dd-note';hash.textContent='原文字符位置 '+hit.start+'–'+hit.end+'；片段 SHA-256 '+hit.sha256;card.append(hash);
      target.append(card);
    }
    const source=document.createElement('p');source.className='dd-note';source.textContent='资料 SHA-256 '+result.document_sha256+'。仅供核对，未验证全文工况和例外条件。';target.append(source);
    setStatus('documentStatus',(result.results.length?'返回 '+result.results.length+' 处原文窗口':'未找到可展示的原文窗口')+'；跳过过长窗口 '+result.oversize_windows_skipped+'；本次模型 Token 0。');
  }catch(e){if(epoch===documentEpoch)setStatus('documentStatus',e.message,true);}
  finally{button.disabled=false;}
});
$('channels').addEventListener('input',clearDocumentResults);
$('file').addEventListener('change',clearDocumentResults);
$('documentPlan').addEventListener('click',async()=>{
  clearDocumentResults();
  const epoch=documentEpoch,button=$('documentPlan');
  let meta;
  try{
    meta=plannerMetadata();delete meta.mechanism;
    if(!$('documentAuthorized').checked||!$('documentText').value.trim())throw new Error('请填写资料并确认处理授权。');
    if(!meta.observable_confirmed)throw new Error('请先确认实际可观测参量。');
  }catch(e){setStatus('documentStatus',e.message,true);return;}
  button.disabled=true;setStatus('documentStatus','正在检查全文机理与限制条件…');
  try{
    const result=await api('/api/v2/diagnostic-design/document-planning',{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({document:$('documentText').value,authorized:true,metadata:meta})});
    if(epoch!==documentEpoch)return;
    const target=$('documentResults');
    const note=document.createElement('p');note.className='dd-note';note.textContent='全文 SHA-256 '+result.document_sha256+'；原文候选仅供审核，未证明完整适用范围或真实物理因果。';target.append(note);
    function source(parent,e){
      const quote=document.createElement('p');quote.style.whiteSpace='pre-wrap';
      quote.textContent=e.id+' ['+e.start+'–'+e.end+'] '+e.text;parent.append(quote);
      const hash=document.createElement('p');hash.className='dd-note';hash.textContent='片段 SHA-256 '+e.sha256;parent.append(hash);
    }
    for(const e of result.restrictions||[])source(target,e);
    if(result.status!=='REVIEW_REQUIRED'){
      const reasons={scope:'全文含限制、否定或动态条件，不能直接抽取为全工况关系。',mapping:'未找到明确的受支持参量关系。',unit:'工程单位需要核对。',ambiguous:'参量映射存在歧义。',budget:'资料或候选超过安全预算。',other:'关系方向或语义不明确。',validation:'候选未通过符号验证。'};
      setStatus('documentStatus',(reasons[result.reason]||'需要补充机理资料。')+' 本次模型 Token 0。',true);
      return;
    }
    for(const c of result.candidates){
      const card=document.createElement('div');card.className='dd-message';
      const heading=document.createElement('strong');heading.textContent=(c.id===result.suggested_id?'目标匹配 · ':'')+c.relation.driver+' → '+c.relation.response;card.append(heading);
      for(const e of c.evidence)source(card,e);
      const apply=document.createElement('button');apply.type='button';apply.textContent='将此原文填入机理说明（仍需审核）';
      apply.addEventListener('click',()=>{
        if(epoch!==documentEpoch)return;
        if($('mechanism').value.trim()&&!window.confirm('将替换现有机理说明。请确认已审核完整资料、设备版本及全部适用条件。'))return;
        $('mechanism').value=c.evidence.map(e=>e.text).join('\n').trim();
        $('mechanism').dispatchEvent(new Event('input',{bubbles:true}));
        documentProof={receipt_id:c.document_receipt_id,relation:c.relation};
        setStatus('documentStatus','已填入原文并绑定来源回执；尚未确认关系。请核对机理、范围与单位后使用现有规划按钮。');
      });
      card.append(apply);target.append(card);
    }
    const plan=result.advisory_task_plan;
    if(plan&&plan.status==='REVIEW_REQUIRED'){
      const header=document.createElement('strong');header.textContent='诊断审核任务（不自动执行）';target.append(header);
      const list=document.createElement('ol');
      for(const task of plan.tasks){
        const item=document.createElement('li');
        item.textContent=task.type==='review_relation'?'核对 '+task.relation.driver+' → '+task.relation.response+'；原文 '+task.evidence.join('、'):'核对证据充分性与后续验证需求';
        if(task.active_discovery_gate){
          const gate=document.createElement('p');gate.className='dd-note';
          gate.textContent='机理歧义时需 '+task.active_discovery_gate.contract+'；不满足稳定性/覆盖条件则拒绝唯一机理结论。';item.append(gate);
        }
        if(task.requirements){
          for(const group of task.requirements){
            const p=document.createElement('p');p.textContent=group.relation.driver+' → '+group.relation.response;
            item.append(p);
            for(const check of group.checks){const q=document.createElement('p');q.className='dd-note';q.textContent='• '+check.description;item.append(q);}
          }
        }
        list.append(item);
      }
      target.append(list);
    }
    setStatus('documentStatus','已提取 '+result.candidates.length+' 条待审核关系；本次模型 Token 0。');
  }catch(e){if(epoch===documentEpoch)setStatus('documentStatus',e.message,true);}
  finally{button.disabled=false;}
});
let activeDiscoveryEpoch=0;
function clearActiveDiscovery(){
  activeDiscoveryEpoch++;$('activeDiscoveryResults').replaceChildren();$('activeDiscoveryStatus').textContent='';
}
for(const id of ['activeDiscoveryFile','activeDiscoveryAuthorized','file']){
  $(id).addEventListener('change',clearActiveDiscovery);
}
for(const id of ['goal','equipment','mechanism']){
  $(id).addEventListener('input',clearActiveDiscovery);
}
$('channels').addEventListener('input',clearActiveDiscovery);
$('activeDiscoveryRun').addEventListener('click',async()=>{
  clearActiveDiscovery();
  const epoch=activeDiscoveryEpoch,button=$('activeDiscoveryRun'),file=$('activeDiscoveryFile').files[0];
  if(!file||!file.size||file.size>2000000||!$('activeDiscoveryAuthorized').checked){
    setStatus('activeDiscoveryStatus','请选择 2 MB 以内的已授权离线仿真证据文件。',true);return;
  }
  button.disabled=true;setStatus('activeDiscoveryStatus','正在计算候选机理后验与信息增益…');
  try{
    // Send original JSON bytes to preserve server-side duplicate-key checks.
    const result=await api('/api/v2/diagnostic-design/active-discovery',{
      method:'POST',headers:{'Content-Type':'application/json'},body:file});
    if(epoch!==activeDiscoveryEpoch)return;
    const out=$('activeDiscoveryResults'),advice=result.advisory;
    const states={UNIQUE_SUPPORTED:'已有候选中存在受支持的唯一结构（尚未认证）',ALTERNATIVES:'仍有多个可信候选',UNIDENTIFIABLE:'当前证据无法区分机理',HYPOTHESIS_CLASS_INADEQUATE:'证据或候选空间不足'};
    const text=document.createElement('p');text.textContent=states[advice.identifiability_status]||advice.status;out.append(text);
    const list=document.createElement('ul');
    for(const c of advice.candidate_structures){
      const row=document.createElement('li');row.textContent=c.structure_id+'：'+(100*c.posterior_mass).toFixed(2)+'%（条件后验）';list.append(row);
    }
    out.append(list);
    if(advice.next_experiment){
      const next=document.createElement('p');next.textContent='建议优先获取离线证据：'+advice.next_experiment.experiment_id+'；成本 '+advice.next_experiment.cost+'（不自动执行）';out.append(next);
    }else{const next=document.createElement('p');next.textContent='没有推荐的进一步实验，请核对候选空间或证据。';out.append(next);}
    const note=document.createElement('p');note.className='dd-note';note.textContent='证据稳定性 '+advice.evidence_stability_status+'；输入 SHA-256 '+result.request_sha256+'。仿真来源与工况适用性未独立验证，不是故障诊断或机理认证。';out.append(note);
    setStatus('activeDiscoveryStatus','离线数值分析完成；本次模型 Token 0。');
  }catch(e){if(epoch===activeDiscoveryEpoch)setStatus('activeDiscoveryStatus',e.message,true);}
  finally{button.disabled=false;}
});
let laggedSolverEpoch=0;
function clearLaggedSolver(){
  laggedSolverEpoch++;$('laggedSolverResults').replaceChildren();$('laggedSolverStatus').textContent='';
}
for(const id of ['laggedSolverFile','laggedSolverAuthorized','file']){
  $(id).addEventListener('change',clearLaggedSolver);
}
$('laggedSolverRun').addEventListener('click',async()=>{
  clearLaggedSolver();
  const epoch=laggedSolverEpoch,button=$('laggedSolverRun'),file=$('laggedSolverFile').files[0];
  if(!file||!file.size||file.size>2000000||!$('laggedSolverAuthorized').checked){
    setStatus('laggedSolverStatus','请选择 2 MB 以内、已授权且不含最终留出的仿真 JSON。',true);return;
  }
  button.disabled=true;setStatus('laggedSolverStatus','正在拟合一阶滞后候选并生成 ISGN 仿真银行…');
  try{
    const result=await api('/api/v2/diagnostic-design/lagged-solver',{
      method:'POST',headers:{'Content-Type':'application/json'},body:file});
    if(epoch!==laggedSolverEpoch)return;
    const out=$('laggedSolverResults'),receipt=result.solver_receipt,active=result.active_discovery,advice=active.advisory;
    const summary=document.createElement('p');
    summary.textContent='模型 '+receipt.model+'；正常训练序列 '+receipt.training_sequences+' 组；采样间隔 '+receipt.sample_interval_s+' s；粒子 '+receipt.particle_count+' 个。';
    out.append(summary);
    const list=document.createElement('ul');
    for(const row of receipt.delay_structures){
      const item=document.createElement('li');
      item.textContent=row.structure_id+'：延迟 '+row.delay_samples+' 个采样点；'+row.particle_count+' 个参数粒子；训练 RMSE 中位数 '+row.median_train_rmse.toPrecision(4);
      list.append(item);
    }
    out.append(list);
    const validation=receipt.validation_report;
    const selected=document.createElement('p');
    selected.textContent='不同场景 ID 验证：'+validation.validation_sequences+' 组；'+validation.selection_status+'；当前预测参考延迟 '+validation.selected_delay_samples+' 个采样点。';
    out.append(selected);
    const shift=document.createElement('p');shift.className='dd-note';
    shift.textContent='分布变化筛查：'+(validation.distribution_shift.drift_suspected?'检测到后半段预测误差持续增长，暂不支持延迟模型选择':'未触发后半段误差增长警报')+'；中位晚/早误差比 '+validation.distribution_shift.median_late_to_early_rmse_ratio.toFixed(3)+'。该规则是保守告警，不用于断言漂移成因。';
    out.append(shift);
    const comparison=document.createElement('table');
    const head=document.createElement('thead'),headRow=document.createElement('tr');
    for(const label of ['延迟','自由递推 RMSE','相对零延迟改善','多重比较校正区间','结论']){
      const th=document.createElement('th');th.textContent=label;headRow.append(th);
    }
    head.append(headRow);comparison.append(head);
    const body=document.createElement('tbody');
    for(const row of validation.comparisons){
      const tr=document.createElement('tr');
      const ci=row.familywise_confidence_interval;
      const values=[String(row.delay_samples),row.median_free_run_rmse.toPrecision(5),
        (100*row.relative_gain_vs_zero_delay).toFixed(2)+'%',
        '['+(100*ci[0]).toFixed(2)+'%, '+(100*ci[1]).toFixed(2)+'%]',row.status];
      for(const value of values){const td=document.createElement('td');td.textContent=value;tr.append(td);}
      body.append(tr);
    }
    comparison.append(body);out.append(comparison);
    const validationNote=document.createElement('p');validationNote.className='dd-note';
    validationNote.textContent='验证序列未用于拟合，也未作为 ISGN 观测；比较使用完整序列自由递推，Bonferroni 校正多个延迟候选。当前仅 4 组验证场景，结论为探索性；场景来源独立性尚未核实，不是最终留出或真实设备精度。';
    out.append(validationNote);
    const state=document.createElement('p');
    state.textContent='ISGN 可辨识性：'+advice.identifiability_status+'；证据稳定性：'+advice.evidence_stability_status+'。';
    out.append(state);
    if(advice.next_experiment){
      const next=document.createElement('p');next.textContent='建议下一项离线证据：'+advice.next_experiment.experiment_id+'；估计成本 '+advice.next_experiment.cost+'（仅建议，不执行）。';out.append(next);
    }else{
      const next=document.createElement('p');next.textContent='当前没有满足正信息增益和预算门槛的下一项实验建议。';out.append(next);
    }
    const note=document.createElement('p');note.className='dd-note';
    note.textContent='机理与原文证据包摘要 '+receipt.hypothesis_bundle_sha256+'；训练数据摘要 '+receipt.solver_request_sha256+'；模型 Token 0。该求解器仅覆盖一阶稳定 ARX 与有限整数延迟，未覆盖高阶、非线性和工况切换机理；不构成物理机理认证。';
    out.append(note);
    setStatus('laggedSolverStatus','求解器与 ISGN 离线计算完成；本次模型 Token 0。');
  }catch(e){if(epoch===laggedSolverEpoch)setStatus('laggedSolverStatus',e.message,true);}
  finally{button.disabled=false;}
});
let saturationSolverEpoch=0;
function clearSaturationSolver(){
  saturationSolverEpoch++;$('saturationSolverResults').replaceChildren();$('saturationSolverStatus').textContent='';
}
for(const id of ['saturationSolverFile','saturationSolverAuthorized','file']){
  $(id).addEventListener('change',clearSaturationSolver);
}
$('saturationSolverRun').addEventListener('click',async()=>{
  clearSaturationSolver();
  const epoch=saturationSolverEpoch,button=$('saturationSolverRun'),file=$('saturationSolverFile').files[0];
  if(!file||!file.size||file.size>2000000||!$('saturationSolverAuthorized').checked){
    setStatus('saturationSolverStatus','请选择 2 MB 以内、已授权且不含最终留出的仿真扫频 JSON。',true);return;
  }
  button.disabled=true;setStatus('saturationSolverStatus','正在拟合双侧饱和模型并生成 ISGN 仿真银行…');
  try{
    const result=await api('/api/v2/diagnostic-design/saturation-solver',{
      method:'POST',headers:{'Content-Type':'application/json'},body:file});
    if(epoch!==saturationSolverEpoch)return;
    const out=$('saturationSolverResults'),receipt=result.solver_receipt,validation=receipt.validation_report;
    const active=result.active_discovery,advice=active.advisory;
    const summary=document.createElement('p');
    summary.textContent='模型 '+receipt.model+'；训练升程/降程 '+receipt.training_direction_counts.INCREASING+'/'+receipt.training_direction_counts.DECREASING+' 组；粒子 '+receipt.particle_count+' 个。';
    out.append(summary);
    const fits=document.createElement('ul');
    for(const row of receipt.fit_models){
      const item=document.createElement('li');
      if(row.structure_id==='saturated_candidate'){
        item.textContent='双侧饱和候选：下限 '+row.median_lower_limit.toPrecision(5)+'；上限 '+row.median_upper_limit.toPrecision(5)+'；训练 RMSE '+row.median_train_rmse.toPrecision(5);
      }else{
        item.textContent='线性基线：训练 RMSE '+row.median_train_rmse.toPrecision(5);
      }
      fits.append(item);
    }
    out.append(fits);
    const selected=document.createElement('p');
    selected.textContent='独立验证：'+validation.validation_sequences+' 组；'+validation.selection_status+'；选择模型：'+validation.selected_model+'。';
    out.append(selected);
    const gain=document.createElement('p');
    gain.textContent='相对线性基线的验证 RMSE 改善 '+(100*validation.median_relative_rmse_gain).toFixed(2)+'%；Bootstrap 区间 ['+(100*validation.relative_gain_confidence_interval[0]).toFixed(2)+'%, '+(100*validation.relative_gain_confidence_interval[1]).toFixed(2)+'%]。';
    out.append(gain);
    const direction=document.createElement('p');direction.className='dd-note';
    direction.textContent='升/降程一致性：'+(validation.directional_consistency.directional_dependence_suspected?'发现方向相关差异，可能存在滞回或工况依赖，静态模型不作结论':'未触发方向依赖预警')+'；中位输出差 '+validation.directional_consistency.median_directional_output_difference.toPrecision(4)+'，判别门槛 '+validation.directional_consistency.threshold.toPrecision(4)+'。';
    out.append(direction);
    const coverage=document.createElement('p');coverage.className='dd-note';
    coverage.textContent='验证区间覆盖：'+(validation.validation_coverage.passed?'低平台、线性区和高平台均有覆盖':'覆盖不足，不能确认双侧饱和')+'。验证数据没有参与拟合或 ISGN 后验。';
    out.append(coverage);
    const state=document.createElement('p');
    state.textContent='ISGN 可辨识性：'+advice.identifiability_status+'；证据稳定性：'+advice.evidence_stability_status+'。';
    out.append(state);
    if(advice.next_experiment){
      const next=document.createElement('p');next.textContent='建议下一项离线证据：'+advice.next_experiment.experiment_id+'；估计成本 '+advice.next_experiment.cost+'（仅建议，不执行）。';out.append(next);
    }else{
      const next=document.createElement('p');next.textContent='当前没有满足正信息增益和预算门槛的下一项实验建议。';out.append(next);
    }
    const note=document.createElement('p');note.className='dd-note';
    note.textContent='机理与原文证据包摘要 '+receipt.hypothesis_bundle_sha256+'；训练数据摘要 '+receipt.solver_request_sha256+'；本次模型 Token 0。仅覆盖静态双侧硬饱和与中间线性区，不构成物理机理认证。';
    out.append(note);
    setStatus('saturationSolverStatus','饱和求解器与 ISGN 离线计算完成；本次模型 Token 0。');
  }catch(e){if(epoch===saturationSolverEpoch)setStatus('saturationSolverStatus',e.message,true);}
  finally{button.disabled=false;}
});
let modelPortfolioEpoch=0;
function clearModelPortfolio(){
  modelPortfolioEpoch++;$('modelPortfolioResults').replaceChildren();$('modelPortfolioStatus').textContent='';
}
for(const id of ['modelPortfolioFile','modelPortfolioAuthorized','file']){
  $(id).addEventListener('change',clearModelPortfolio);
}
$('modelPortfolioRun').addEventListener('click',async()=>{
  clearModelPortfolio();
  const epoch=modelPortfolioEpoch,button=$('modelPortfolioRun'),file=$('modelPortfolioFile').files[0];
  if(!file||!file.size||file.size>2000000||!$('modelPortfolioAuthorized').checked){
    setStatus('modelPortfolioStatus','请选择 2 MB 以内、已授权且不含最终留出的联合仿真 JSON。',true);return;
  }
  button.disabled=true;setStatus('modelPortfolioStatus','正在拟合两个候选模型，并执行一次联合 ISGN/DOR 规划…');
  try{
    const result=await api('/api/v2/diagnostic-design/model-portfolio',{
      method:'POST',headers:{'Content-Type':'application/json'},body:file});
    if(epoch!==modelPortfolioEpoch)return;
    const out=$('modelPortfolioResults'),receipt=result.portfolio_receipt;
    const active=result.active_discovery,advice=active.advisory;
    const summary=document.createElement('p');
    summary.textContent='共享训练场景 '+receipt.training_sequences+' 组；共享验证场景 '+receipt.validation_sequences+' 组；校准回放 '+receipt.merge_report.calibration_observation_count+' 组。两个模型共用同一批验证场景。';
    out.append(summary);
    const adapters=document.createElement('ul');
    for(const family of ['lagged_response','saturation']){
      const row=receipt.adapter_statuses[family],item=document.createElement('li');
      item.textContent=family+'：'+row.status+(row.model?'；'+row.model:'')+(row.validation_status?'；'+row.validation_status:'')+(row.reason?'；'+row.reason:'');
      adapters.append(item);
    }
    out.append(adapters);
    const compression=document.createElement('p');compression.className='dd-note';
    compression.textContent='联合粒子库：'+receipt.merge_report.particle_count_before_compression+' → '+receipt.merge_report.particle_count_after_compression+' 个；压缩 '+(100*receipt.merge_report.particle_compression_ratio).toFixed(1)+'%；各有效机理族先验质量相等。';
    out.append(compression);
    const cross=receipt.cross_family_validation;
    const selected=document.createElement('p');
    selected.textContent='跨机理验证结论：'+cross.selection_status+'；'+(cross.selected_model?'已通过自身门槛并在所有有效竞争模型中取得统计区分优势：'+cross.selected_model:'目前没有足够证据确认跨机理优胜者，保留候选竞争')+'。';
    out.append(selected);
    const policy=document.createElement('p');policy.className='dd-note';
    policy.textContent='每种机理先与自身预注册基线比较；只有通过本族门槛的候选才进入跨机理配对比较。跨机理不再使用验证集逐场景挑选“最佳基线”，而是在完全相同的场景上直接比较候选 RMSE，并对每一对模型的两个比较方向统一进行 Bonferroni 校正。';
    out.append(policy);
    const table=document.createElement('table'),thead=document.createElement('thead'),hr=document.createElement('tr');
    for(const label of ['候选模型','验证 RMSE 中位数','本族门槛','配对胜场','状态']){
      const th=document.createElement('th');th.textContent=label;hr.append(th);
    }
    thead.append(hr);table.append(thead);
    const body=document.createElement('tbody');
    for(const row of cross.candidate_gate_results){
      const tr=document.createElement('tr');
      const values=[row.model,row.median_validation_rmse.toPrecision(5),
        row.within_family_gate_passed?'通过':'未通过',
        row.pairwise_wins+'/'+row.pairwise_rivals,row.status];
      for(const value of values){const td=document.createElement('td');td.textContent=value;tr.append(td);}
      body.append(tr);
    }
    table.append(body);out.append(table);
    if(cross.pairwise_comparisons.length){
      const pairTable=document.createElement('table'),pairHead=document.createElement('thead'),pairRow=document.createElement('tr');
      for(const label of ['模型 A / 模型 B','A 相对 B 改善','家族校正区间','判定']){
        const th=document.createElement('th');th.textContent=label;pairRow.append(th);
      }
      pairHead.append(pairRow);pairTable.append(pairHead);
      const pairBody=document.createElement('tbody');
      for(const pair of cross.pairwise_comparisons){
        const tr=document.createElement('tr'),ci=pair.a_vs_b_familywise_interval;
        const verdict=pair.a_beats_b?pair.model_a+' 胜出':(pair.b_beats_a?pair.model_b+' 胜出':'未区分');
        const values=[pair.model_a+' / '+pair.model_b,
          (100*pair.mean_relative_gain_a_vs_b).toFixed(2)+'%',
          '['+(100*ci[0]).toFixed(2)+'%, '+(100*ci[1]).toFixed(2)+'%]',
          verdict];
        for(const value of values){const td=document.createElement('td');td.textContent=value;tr.append(td);}
        pairBody.append(tr);
      }
      pairTable.append(pairBody);out.append(pairTable);
    }
    const entropy=document.createElement('p');
    entropy.textContent='联合结构熵：'+active.initial_entropy_bits.toFixed(4)+' → '+active.posterior_entropy_bits.toFixed(4)+' bits；ISGN 可辨识性：'+advice.identifiability_status+'；证据稳定性：'+advice.evidence_stability_status+'。';
    out.append(entropy);
    if(advice.next_experiment){
      const next=document.createElement('p');
      next.textContent='DOR 建议下一项离线证据：'+advice.next_experiment.experiment_id+'；估计成本 '+advice.next_experiment.cost+'（仅建议，不执行）。';
      out.append(next);
    }else{
      const next=document.createElement('p');next.textContent='当前没有满足正信息增益与预算门槛的下一项实验建议。';out.append(next);
    }
    const note=document.createElement('p');note.className='dd-note';
    note.textContent='本次一次联合 ISGN/DOR 调用；LLM 调用 0 次、输入/输出 Token 均为 0。验证数据未参与拟合或后验；场景来源独立性仍由操作者声明，机理空间覆盖不完整，结果不构成物理机理认证。'+(result.planning_scope_note?' '+result.planning_scope_note:'');
    out.append(note);
    setStatus('modelPortfolioStatus','联合机理规划完成；本次 1 次 ISGN/DOR，模型 Token 0。');
  }catch(e){if(epoch===modelPortfolioEpoch)setStatus('modelPortfolioStatus',e.message,true);}
  finally{button.disabled=false;}
});
let hypothesisBusy=false,hypothesisEpoch=0;
function clearHypotheses(){
  hypothesisEpoch++;$('hypothesisResults').replaceChildren();$('hypothesisResults').hidden=true;
  $('hypothesisStatus').textContent='';
}
function plannerButtons(){
  const available=!!plannerConfig&&(plannerConfig.assistant_available||plannerConfig.configured)&&!!inspected;
  const cloudBlocked=plannerConfig&&plannerConfig.provider==='openai'&&!plannerConfig.assistant_available&&!$('plannerCloudConsent').checked;
  $('plannerAsk').disabled=plannerBusy||hypothesisBusy||!available||!!cloudBlocked;
  const modelExpansionBlocked=hypothesisBusy||plannerBusy||!inspected||!plannerConfig||!plannerConfig.configured||(plannerConfig.provider==='openai'&&!$('plannerCloudConsent').checked);
  $('hypothesisExpand').hidden=!plannerConfig?.configured;
  $('hypothesisExpand').disabled=!!modelExpansionBlocked;
  $('documentHypothesisExpand').disabled=hypothesisBusy||plannerBusy||!inspected||!$('documentAuthorized').checked||!$('documentText').value.trim();
}
async function expandHypotheses(fromDocument){
  if(hypothesisBusy||plannerBusy||(!fromDocument&&(!plannerConfig||!plannerConfig.configured)))return;
  let meta;try{
    meta=plannerMetadata();
    if(!meta.observable_confirmed)throw new Error('请先确认所选参量为实际可观测数据');
    if(!meta.equipment.trim()||!meta.goal.trim()||!meta.time_column||(!fromDocument&&!meta.mechanism.trim()))throw new Error('请填写设备、目标、真实时间列及机理或已授权资料');
    if(fromDocument&&(!$('documentAuthorized').checked||!$('documentText').value.trim()))throw new Error('请填写并确认资料处理授权');
    if(!fromDocument&&plannerConfig.provider==='openai'&&!$('plannerCloudConsent').checked)throw new Error('请先确认资料传输授权');
  }catch(e){setStatus('hypothesisStatus',e.message,true);return;}
  const epoch=++hypothesisEpoch,cloud=$('plannerCloudConsent').checked;
  const request={metadata:meta,cloud_consent:cloud};
  if(fromDocument){delete meta.mechanism;request.document=$('documentText').value;request.authorized=true;delete request.cloud_consent;}
  hypothesisBusy=true;plannerButtons();$('hypothesisResults').hidden=true;$('hypothesisResults').replaceChildren();
  setStatus('hypothesisStatus',fromDocument?'正在本机提取带原文依据的候选机理…':'正在生成有限候选机理；最多一次模型调用…');
  try{
    const result=await api('/api/v2/diagnostic-design/'+(fromDocument?'document-hypothesis-evidence':'hypothesis-expansion'),{
      method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify(request)});
    if(epoch!==hypothesisEpoch)return;
    const out=$('hypothesisResults');out.hidden=false;
    const title=document.createElement('strong');title.textContent='候选机理结构（仅供审核）';out.append(title);
    if(fromDocument){const note=document.createElement('p');note.className='dd-note';note.textContent='本机证据优先抽取；模型调用 0 次、Token 0。来源 SHA-256 '+result.document_sha256+'；原文片段均保留偏移与哈希。候选仍需人工核对，全文语义覆盖未经证明。';out.append(note);}
    if(result.reason){const msg=document.createElement('p');msg.className='dd-note';msg.textContent=({unsupported_family:'发现当前求解器尚不支持的机理类型。',ambiguous_mapping:'输入与响应参量方向不明确。',negative_or_unresolved_evidence:'原文存在否定或未解决的证据。',no_supported_relation:'没有找到足够明确的受支持关系。',candidate_budget:'候选数量超出安全预算。',clause_budget:'资料条款数量超出处理预算。'}[result.reason]||'需要补充机理证据。')+' 不自动调用模型、不生成诊断结论。';out.append(msg);}
    for(const rejection of result.rejections||[]){const p=document.createElement('p');p.className='dd-note';p.textContent='未采用原文 '+(rejection.source_id||rejection.source_ids?.join('、')||'')+'：'+rejection.reason;out.append(p);}
    for(const c of result.candidates){
      const card=document.createElement('div');card.className='dd-message';
      const h=document.createElement('strong');h.textContent=c.id+' · '+c.family+' · '+c.support_status+' · '+c.scope;card.append(h);
      const pair=document.createElement('p');pair.textContent=c.driver.name+' ('+c.driver.unit+') → '+c.response.name+' ('+c.response.unit+')';card.append(pair);
      for(const e of c.evidence){const p=document.createElement('p');p.className='dd-note';p.textContent='原文依据 '+e.id+'：'+e.text;card.append(p);}
      for(const e of c.contradictions){const p=document.createElement('p');p.className='dd-note';p.textContent='冲突依据 '+e.id+'：'+e.text;card.append(p);}
      const assumptions=document.createElement('p');assumptions.className='dd-note';assumptions.textContent='假设：'+c.assumption_codes.join('、')+'；区分信号：'+c.signal_codes.join('、');card.append(assumptions);
      const adapter=c.simulator_contract.adapter;
      const adapterNote=adapter==='EXISTING_AAS_RELATION_FAMILY'?'现有关系族可作为起点，仍需提供仿真样本。':
        (adapter==='FIRST_ORDER_ARX1_INTEGER_DELAY/1'?'已有一阶稳定整数延迟 ARX 求解器；先核查采样间隔和独立场景。':adapter==='STATIC_TWO_SIDED_SATURATION_CLIP/1'?'已有静态双侧饱和求解器；需审核升/降程扫频和平台覆盖后才能生成 ISGN 仿真银行。':'需要新增求解器适配器。');
      const sim=document.createElement('p');sim.className='dd-note';sim.textContent='仿真需求：'+c.simulator_contract.inputs.join('、')+'；所需输出：'+c.simulator_contract.outputs.join('、')+'；'+adapterNote;card.append(sim);
      const warning=document.createElement('p');warning.className='dd-note';warning.textContent='未生成参数或仿真样本；不能直接进入 ISGN 后验计算。';card.append(warning);
      out.append(card);
    }
    if(result.advisory_plan&&result.advisory_plan.tasks.length){
      const names={review_hypothesis:'核对机理及来源',review_conflicting_evidence:'核对冲突证据',review_shared_observations:'统一核对观测条件',prepare_relation_reference:'准备正常参照数据',prepare_offline_solver_inputs:'准备离线求解器输入',review_missing_solver:'补充审核过的求解器',review_joint_discrimination:'审核联合机理辨识方案'};
      const checks={verify_channel_direction_and_units:'核对参量方向和单位',verify_normal_reference_and_context:'确认正常参照与适用工况',separate_train_validation_calibration:'隔离训练、校准与验证场景',exclude_labels_final_and_hidden_truth:'排除标签、最终留出和隐藏真值',review_both_solver_contracts:'审核两种求解器',identical_heldout_scenarios:'使用相同独立验证场景',family_specific_admission_before_comparison:'先通过各结构的独立准入检查',truth_free_simulation_bank_and_budget:'准备无隐藏真值的仿真样本及预算',time_aligned_command_measurement:'同步指令与测量',same_engineering_unit:'相同工程单位',normal_input_output_pairs:'正常输入输出样本',input_range:'覆盖输入范围',time_history:'完整时间序列',sampling_interval:'真实采样间隔',lagged_input_output_pairs:'滞后输入输出样本',monotonic_input_output_sweeps:'单调升/降程输入输出',lower_and_upper_plateau_coverage:'覆盖上下饱和平台',linear_interior:'覆盖线性区间',up_down_sweep_history:'升降程历史',direction_of_travel:'运动方向',context_labels:'工况标识',stratified_normal_replay:'分工况正常回放',operator_defined_observables:'人工确认可观测量'};
      const panel=document.createElement('div');panel.className='dd-message';
      const head=document.createElement('strong');head.textContent='下一步诊断任务（本机规划，新增模型 Token 0）';panel.append(head);
      const list=document.createElement('ol');
      for(const task of result.advisory_plan.tasks){
        const item=document.createElement('li');
        item.textContent=task.id+' '+(names[task.kind]||task.kind)+' · '+task.candidate_ids.join('、')+
          (task.depends_on.length?'（先完成 '+task.depends_on.join('、')+'）':'')+
          (task.adapter?' · '+task.adapter:'');
        if(task.requirements){const p=document.createElement('p');p.className='dd-note';p.textContent=task.requirements.map(x=>checks[x]||x).join('；');item.append(p);}
        list.append(item);
      }
      panel.append(list);
      const warn=document.createElement('p');warn.className='dd-note';warn.textContent='以上是人工审核和数据准备任务，不是已执行的诊断或复测。不会自动改变冻结计划。';panel.append(warn);out.append(panel);
    }
    if(fromDocument&&result.candidates.length>1){
      const selector=document.createElement('button');selector.type='button';
      selector.textContent='按检测目标筛选候选（本机 0 Token）';
      const experimental=document.createElement('button');experimental.type='button';
      experimental.textContent='实验：模型筛选（最多 1 次调用）';
      const selectorNote=document.createElement('p');selectorNote.className='dd-note';
      selectorNote.textContent='本机依据目标参量、领域词汇和机理词筛选；歧义时澄清。实验模型尚未通过语义验收，不会自动调用。';
      const competition=document.createElement('button');competition.type='button';
      competition.textContent='规划竞争机理辨识（本机，不执行）';
      out.append(selector,experimental,competition,selectorNote);
      competition.addEventListener('click',async()=>{
        if(selector.disabled||experimental.disabled||competition.disabled||!$('documentAuthorized').checked)return;
        selector.disabled=true;experimental.disabled=true;competition.disabled=true;
        const selectionEpoch=hypothesisEpoch;
        setStatus('hypothesisStatus','正在核对竞争机理及辨识条件…');
        try{
          const meta=plannerMetadata();delete meta.mechanism;
          const result=await api('/api/v2/diagnostic-design/competition-plan',{
            method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({schema:'AAS-COMPETITION-PLAN-REQUEST/1',document:$('documentText').value,
              authorized:true,metadata:meta,model_focus:false})
          });
          if(selectionEpoch!==hypothesisEpoch)return;
          const panel=document.createElement('div');panel.className='dd-message';
          const title=document.createElement('strong');
          title.textContent=result.competition_candidate_ids.length?'保留竞争机理：'+result.competition_candidate_ids.join('、'):'请明确同一响应参量及原文证据';
          panel.append(title);
          for(const c of result.competition_candidates){
            const p=document.createElement('p');p.textContent=c.id+' · '+c.family+' · '+c.driver.name+' → '+c.response.name;panel.append(p);
          }
          const note=document.createElement('p');note.className='dd-note';
          note.textContent=result.numerical_adapter_available?'数值辨识需人工审核：准备同一参量对的独立训练、验证、校准回放及候选仿真预算。':'当前缺少明确目标或完整联合求解器；不会删除候选来强行求解。';
          panel.append(note);
          const taskNames={review_hypothesis:'核对机理及来源',review_shared_observations:'统一核对观测条件',prepare_relation_reference:'准备正常参照数据',prepare_offline_solver_inputs:'准备离线求解器输入',review_missing_solver:'补充审核过的求解器',review_joint_discrimination:'审核联合机理辨识方案'};
          const list=document.createElement('ol');
          for(const t of result.review_plan.tasks){
            const li=document.createElement('li');li.textContent=(taskNames[t.kind]||t.kind)+' · '+t.candidate_ids.join('、')+
              (t.depends_on.length?'（先完成 '+t.depends_on.join('、')+'）':'');list.append(li);
          }
          if(list.childElementCount)panel.append(list);
          const cost=document.createElement('p');cost.className='dd-note';
          cost.textContent='本次模型调用 '+result.generation_calls+' 次，新增 Token '+(result.input_tokens+result.output_tokens)+'；未执行实验。';panel.append(cost);
          out.append(panel);
          setStatus('hypothesisStatus',result.competition_candidate_ids.length?'竞争机理规划完成；请审核候选与数据要求。':'暂不能形成竞争机理规划；请补充目标或原文。',!result.competition_candidate_ids.length);
        }catch(e){if(selectionEpoch===hypothesisEpoch)setStatus('hypothesisStatus',e.message,true);}
        finally{selector.disabled=false;experimental.disabled=false;competition.disabled=false;}
      });
      async function runSelection(policy){
        if(selector.disabled||experimental.disabled||competition.disabled||!$('documentAuthorized').checked)return;
        selector.disabled=true;experimental.disabled=true;competition.disabled=true;
        const selectionEpoch=hypothesisEpoch;
        setStatus('hypothesisStatus','正在按检测目标筛选已验证候选…');
        try{
          const selectionMeta=plannerMetadata();delete selectionMeta.mechanism;
          const selection=await api('/api/v2/diagnostic-design/document-hypothesis-select',{
            method:'POST',headers:{'Content-Type':'application/json'},
            body:JSON.stringify({
              document:$('documentText').value,authorized:true,
              metadata:selectionMeta,cloud_consent:$('plannerCloudConsent').checked,
              selection_policy:policy
            })
          });
          if(selectionEpoch!==hypothesisEpoch)return;
          const panel=document.createElement('div');panel.className='dd-message';
          const head=document.createElement('strong');
          const states={
            SELECTED_LOCALLY:'本机根据目标与机理证据完成筛选（0 Token）',
            SELECTED_BY_MODEL:'模型仅从已有候选编号中完成筛选',
            CLARIFICATION_REQUIRED:'证据不足，需要澄清',
            NEEDS_OPERATOR_SELECTION:'无法自动筛选，请人工选择'
          };
          head.textContent=states[selection.selection_status]||selection.selection_status;
          panel.append(head);
          const ids=document.createElement('p');
          ids.textContent='选中候选：'+(selection.selected_candidate_ids.length?selection.selected_candidate_ids.join('、'):'无');
          panel.append(ids);
          const usageNow=selection.selection_current_usage||selection.selection_usage||{};
          const usage=document.createElement('p');usage.className='dd-note';
          const fmtToken=value=>Number.isInteger(value)?String(value):'未返回';
          usage.textContent='筛选模型调用 '+(selection.selection_generation_calls||0)+' 次；输入 '+fmtToken(usageNow.input_tokens)+' Token；输出 '+fmtToken(usageNow.output_tokens)+' Token；输出上限 '+selection.selection_max_output_tokens+' Token。';
          panel.append(usage);
          for(const qcode of selection.selection_questions||[]){
            const q=document.createElement('p');q.className='dd-note';q.textContent='待澄清：'+qcode;panel.append(q);
          }
          if(selection.goal_grounding){
            const local=selection.goal_grounding;
            const note=document.createElement('p');note.className='dd-note';
            note.textContent=local.reason==='GROUNDED'?'目标依据（仅供审核）：':'请明确检测哪个响应参量或哪种机理：';
            panel.append(note);
            for(const segment of local.segments){
              const line=document.createElement('p');line.className='dd-note';
              const hits=segment.channel_hits.map(h=>h.text+' → '+(h.channel_names.join('、')||'未找到可观测参量'))
                .concat(segment.family_hits.map(h=>h.text+' → '+h.family));
              line.textContent=(hits.join('；')||'没有明确目标词')+'；匹配候选 '+(segment.matched_candidate_ids.join('、')||'无');
              panel.append(line);
            }
            if(!selection.selected_candidate_ids.length){
              for(const candidate of local.alternatives){
                const line=document.createElement('p');line.className='dd-note';
                line.textContent=candidate.id+' · '+candidate.driver+' → '+candidate.response+' · '+candidate.family+' · '+candidate.support_status;
                panel.append(line);
              }
            }
          }
          if(selection.selection_error){const err=document.createElement('p');err.className='dd-note';err.textContent=selection.selection_error;panel.append(err);}
          for(const candidate of selection.selected_candidates||[]){
            const item=document.createElement('p');item.textContent=candidate.id+' · '+candidate.family+' · '+candidate.driver.name+' → '+candidate.response.name+' · '+candidate.scope;panel.append(item);
          }
          const tasks=selection.advisory_plan&&selection.advisory_plan.tasks||[];
          if(tasks.length){
            const list=document.createElement('ol');
            for(const task of tasks){
              const item=document.createElement('li');
              item.textContent=task.id+' '+task.kind+' · '+task.candidate_ids.join('、')+
                (task.depends_on.length?'（先完成 '+task.depends_on.join('、')+'）':'');
              list.append(item);
            }
            panel.append(list);
          }
          const warning=document.createElement('p');warning.className='dd-note';
          warning.textContent='筛选结果仍需人工审核，不会自动执行诊断、复测或遥控操作。';panel.append(warning);
          out.append(panel);
          setStatus('hypothesisStatus',selection.selected_candidate_ids.length?'候选筛选完成；请审核选中机理与任务依赖。':'候选未被自动选定；请补充检测目标或人工选择。',!selection.selected_candidate_ids.length);
        }catch(e){if(selectionEpoch===hypothesisEpoch)setStatus('hypothesisStatus',e.message,true);}
        finally{selector.disabled=false;experimental.disabled=false;competition.disabled=false;}
      }
      selector.addEventListener('click',()=>runSelection('grounded'));
      experimental.addEventListener('click',()=>runSelection('r411_experimental'));
    }
    if(result.questions.length){const q=document.createElement('p');q.textContent='待澄清：'+result.questions.join('、');out.append(q);}
    const usageNow=result.current_usage||result.usage||{input_tokens:0,output_tokens:0,cached_input_tokens:0};
    const usage=document.createElement('p');usage.className='dd-note';
    const schemaNote=Number.isFinite(result.schema_reduction_percent)?' Schema 字节裁剪 '+result.schema_reduction_percent+'%。':'';
    const familyNote=result.allowed_families?' 候选结构族 '+result.allowed_families.join('、')+'。':'';
    usage.textContent='本次模型调用 '+(result.generation_calls??0)+' 次；本次输入 '+(usageNow.input_tokens??0)+' Token；本次输出 '+(usageNow.output_tokens??0)+' Token。'+schemaNote+familyNote+(result.cache_hit?'缓存命中（本次新增 Token 0）。':'');out.append(usage);
    setStatus('hypothesisStatus',result.candidates.length?'候选已生成；请先核对原文证据、适用范围和仿真适配要求。':'未生成可审核候选；请补充证据或明确参量映射。',!result.candidates.length);
  }catch(e){if(epoch===hypothesisEpoch)setStatus('hypothesisStatus',e.message,true);}
  finally{hypothesisBusy=false;plannerButtons();}
}
$('hypothesisExpand').addEventListener('click',()=>expandHypotheses(false));
$('documentHypothesisExpand').addEventListener('click',()=>expandHypotheses(true));
for(const id of ['documentText','documentAuthorized'])$(id).addEventListener('input',()=>{clearHypotheses();plannerButtons();});

function clearProof(){
  if(plannerProof){$('relationConfirmed').checked=false;plannerProof=null;}
  $('plannerApplied').hidden=true;
}
function clearPlanner(){
  plannerEpoch++;clearProof();plannerResult=null;$('plannerResults').hidden=true;
  $('plannerAsk').textContent='检查参量关系';
  $('plannerAsk').classList.add('primary');
  $('plannerIntro').hidden=false;
  $('plannerUsage').textContent='';
  $('plannerCandidates').replaceChildren();$('plannerQuestions').replaceChildren();
  $('plannerCloudConsent').checked=false;plannerButtons();
}
function invalidateMechanismRelation(){
  clearPlanner();clearHypotheses();
  if($('relationKind').value){
    $('relationKind').value='';refreshRelation();
    $('relationStaleNotice').hidden=false;
  }
  $('relationConfirmed').checked=false;
}
$('mechanism').addEventListener('input',invalidateMechanismRelation);
$('skipStaleRelation').addEventListener('click',()=>{
  $('relationKind').value='';refreshRelation();$('relationStaleNotice').hidden=true;
  setStatus('plannerStatus','已取消旧参量关系。可以继续使用纯数据检测；如需机理约束，请重新检查并确认。');
  $('audit').focus();
});
function evidenceText(parent,items){
  if(!items.length)return;
  const details=document.createElement('details');
  const summary=document.createElement('summary');
  summary.textContent='查看原文依据';
  details.append(summary);
  for(const evidence of items){
    const quote=document.createElement('blockquote');
    quote.textContent=evidence.id+' · '+evidence.text;
    details.append(quote);
  }
  parent.append(details);
}
function renderPlannerQuestions(questions){
  if(!questions.length)return;
  const list=$('plannerQuestions');
  const first=questions[0];
  const panel=document.createElement('div');
  panel.className='dd-message';
  const question=document.createElement('label');
  question.htmlFor='plannerAnswer';
  question.textContent=first.question;
  const answer=document.createElement('textarea');
  answer.id='plannerAnswer';
  answer.rows=2;
  answer.placeholder='填写你能从设备资料确认的情况';
  answer.maxLength=$('mechanism').maxLength;
  const apply=document.createElement('button');
  apply.type='button';
  apply.textContent='补入机理说明';
  apply.className='primary';
  apply.disabled=true;
  answer.addEventListener('input',event=>{
    event.stopPropagation();
    apply.disabled=!answer.value.trim();
  });
  apply.addEventListener('click',()=>{
    const field=$('mechanism');
    const updated=[field.value,answer.value.trim()].filter(Boolean).join('\n');
    if(updated.length>field.maxLength){
      setStatus('plannerStatus','机理说明最多 '+field.maxLength+' 字，请缩短回答后再补入。',true);
      answer.focus();
      return;
    }
    field.value=updated;
    field.dispatchEvent(new Event('input',{bubbles:true}));
    setStatus('plannerStatus','已补入机理说明。请重新检查参量关系。');
    $('plannerAsk').focus();
  });
  panel.append(question,answer,apply);
  evidenceText(panel,first.evidence);
  list.append(panel);
  if(questions.length>1){
    const more=document.createElement('details');
    const summary=document.createElement('summary');
    summary.textContent='其余待核对问题（'+(questions.length-1)+'）';
    more.append(summary);
    for(const other of questions.slice(1)){
      const text=document.createElement('p');
      text.textContent=other.question;
      more.append(text);
      evidenceText(more,other.evidence);
    }
    list.append(more);
  }
}
function renderPlanner(r){
  plannerResult=r;$('plannerResults').hidden=false;$('plannerCandidates').replaceChildren();$('plannerQuestions').replaceChildren();
  const target=$('plannerCandidates');
  $('plannerIntro').hidden=true;
  $('plannerAsk').textContent='重新检查';
  $('plannerAsk').classList.remove('primary');
  if(r.document_provenance){
    const details=document.createElement('details');
    const summary=document.createElement('summary');
    summary.textContent='查看来源文档';
    const source=document.createElement('p');source.className='dd-note';
    source.textContent='来源文档已绑定：SHA-256 '+r.document_provenance.document_sha256+
      '；证据段 '+r.document_provenance.evidence_spans.map(x=>x.id+' ['+x.start+'–'+x.end+']').join('、')+
      '。该回执随人工确认进入冻结计划，但不证明文档真实性或物理关系正确。';
    details.append(summary,source);
    target.append(details);
  }
  for(const [i,c] of r.candidates.entries()){
    const item=document.createElement('div');item.className='dd-message';const title=document.createElement('strong');
    title.textContent=c.relation?((c.relation.kind==='tracking_difference'?'跟踪误差：':'经验响应：')+c.relation.response+' ← '+c.relation.driver):'参量映射待澄清';item.append(title);evidenceText(item,c.evidence);
    if(c.blockers.length){const p=document.createElement('p');p.className='dd-error';p.textContent=c.blockers.join('；');item.append(p);}
    else{const b=document.createElement('button');b.type='button';b.textContent='采用此建议（仍需确认）';
      if(r.candidates.length===1&&!r.questions.length)b.className='primary';
      b.addEventListener('click',()=>{
        if(plannerResult!==r)return;
        $('relationKind').value=c.relation.kind;refreshRelation();
        $('relationDriver').value=c.relation.driver;$('relationResponse').value=c.relation.response;
        if(!$('relationDriver').value||!$('relationResponse').value){clearPlanner();setStatus('plannerStatus','参量已变化，请重新规划',true);return;}
        plannerProof={proposal_id:r.proposal_id,candidate_index:i};$('relationConfirmed').checked=false;
        $('plannerApplied').hidden=false;
        $('plannerApplied').textContent='已填入助手建议。请核对参量方向、单位与适用工况。';
        invalidate();
        $('relationConfirmed').focus();
      });item.append(b);}
    target.append(item);
  }
  const plan=r.advisory_task_plan;
  if(plan){
    const panel=document.createElement('details');panel.id='plannerTaskPlan';panel.className='dd-message';
    const heading=document.createElement('summary');heading.textContent='查看相关机理的诊断任务规划';panel.append(heading);
    const note=document.createElement('p');note.className='dd-note';note.textContent='仅供人工审核的上游关系与证据需求；不是自动执行计划或真实因果判定。';panel.append(note);
    if(plan.status!=='REVIEW_REQUIRED'){
      const reason=document.createElement('p');reason.textContent='当前关系图不足以形成无环审核任务，请先澄清机理。';panel.append(reason);
    }else{
      const sourceById=new Map((plan.evidence_catalog||[]).map(e=>[e.id,e.text]));
      const order=new Map(plan.tasks.map((t,i)=>[t.id,i+1]));
      const list=document.createElement('ol');
      for(const t of plan.tasks){
        const li=document.createElement('li');
        const title=document.createElement('strong');
        title.textContent=t.type==='review_relation'?
          '核对关系：'+t.relation.driver+' → '+t.relation.response+'（'+(t.relation.kind==='tracking_difference'?'跟踪':'经验响应')+'）':
          '核对证据充分性与后续验证需求';
        li.append(title);
        const requirement=document.createElement('p');requirement.className='dd-note';
        const steps=(t.depends_on||[]).map(id=>order.get(id)).filter(Number.isInteger);
        requirement.textContent=(steps.length?'依赖步骤 '+steps.join('、')+'；':'')+
          (t.type==='review_relation'?'核对参量、单位、方向与适用工况；确认后才考虑 autogen 单关系建模。':
          '检查正常训练、校准与验证证据；DOR 当前可用于已确认关系的后续校准，不会自动复测。');
        li.append(requirement);
        if(t.requirements&&t.requirements.length){
          for(const group of t.requirements){
            const heading=document.createElement('p');heading.className='dd-note';
            heading.textContent=group.relation.driver+' → '+group.relation.response+'：证据核对清单';li.append(heading);
            const checks=document.createElement('ul');
            for(const check of group.checks){
              const item=document.createElement('li');
              item.textContent=check.description+'（需核对：'+check.evidence_roles.join('、')+'）';
              checks.append(item);
            }
            li.append(checks);
          }
          const gate=t.active_discovery_gate;
          if(gate){
            const active=document.createElement('p');active.className='dd-note';
            active.textContent='机理仍有多种候选时，要求 DOR/ISGN 返回 '+gate.contract+'；唯一机理必须同时满足后验归一、证据稳定和候选空间覆盖。';li.append(active);
          }
          const policy=document.createElement('p');policy.className='dd-note';
          policy.textContent='缺少证据时请求人工补充；DOR 不会自动发起复测或改变数据。';li.append(policy);
        }
        if(t.evidence&&t.evidence.length){
          const quote=document.createElement('p');quote.className='dd-note';quote.textContent='原文依据：'+t.evidence.map(id=>id+' '+(sourceById.get(id)||'')).join(' ｜ ');li.append(quote);
        }
        list.append(li);
      }
      panel.append(list);
    }
    target.append(panel);
  }
  renderPlannerQuestions(r.questions);
  const u=r.usage||{},a=r.current_usage||{};
  const fmt=x=>Number.isInteger(x)?String(x):'未返回';
  $('plannerUsage').textContent=(r.route==='LOCAL_UNIQUE_PROPOSAL'?'本地唯一候选检索；':r.route==='LOCAL_CATALOG_GOAL_PROPOSAL'?'领域术语精确映射；':r.route&&r.route.startsWith('LOCAL_')?'本地检查/澄清；':'')+(r.cache_hit?'复用相同输入的短时缓存；本次新生成0次。':'本次模型生成'+r.generation_calls+'次。')+' 输入 Token '+fmt(a.input_tokens)+'；输出 Token '+fmt(a.output_tokens)+'；服务端缓存 Token '+fmt(a.cached_input_tokens)+(r.cache_hit?'；原请求输入 '+fmt(u.input_tokens)+' / 输出 '+fmt(u.output_tokens):'')+'。';
}
async function plannerStatus(){
  try{plannerConfig=await api('/api/v2/diagnostic-design/planner-status');
    $('plannerCloudWrap').hidden=plannerConfig.provider!=='openai';setStatus('plannerAvailability',plannerConfig.message+(plannerConfig.configured?' · '+plannerConfig.model:''));
      if(!plannerConfig.assistant_available&&!plannerConfig.configured){
      $('plannerIntro').textContent='助手暂不可用，可手动设置参量关系或直接继续检测。';
    }
  }catch(e){
    setStatus('plannerAvailability','机理助手状态不可用',true);
    $('plannerIntro').textContent='助手暂不可用，可直接继续检测。';
  }
  plannerButtons();
}
$('plannerCloudConsent').addEventListener('change',plannerButtons);
$('plannerAsk').addEventListener('click',async()=>{
 if(plannerBusy||!plannerConfig||!(plannerConfig.assistant_available||plannerConfig.configured))return;
 let meta;try{meta=plannerMetadata();if(!meta.observable_confirmed)throw new Error('请先确认所选参量为实际可观测数据');if(!meta.equipment.trim()||!meta.goal.trim()||!meta.mechanism.trim()||!meta.time_column)throw new Error('请填写设备、目标、机理和真实时间列');}
 catch(e){setStatus('plannerStatus',e.message,true);return;}
 const cloud=$('plannerCloudConsent').checked;
 clearPlanner();const e=plannerEpoch;plannerBusy=true;plannerButtons();setStatus('plannerStatus','正在检索机理关系并按需规划…');
 try{const r=await api('/api/v2/diagnostic-design/planner',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({metadata:meta,cloud_consent:cloud,...(documentProof?{document_receipt_id:documentProof.receipt_id}:{})})});
   if(e!==plannerEpoch)return;renderPlanner(r);
   setStatus('plannerStatus',r.questions.length?'请先核对这个问题。':r.candidates.length?'请核对候选关系。':'尚未找到可确认的关系。可补充上方机理说明或直接继续检测。');
 }catch(err){if(e===plannerEpoch)setStatus('plannerStatus',err.message+'。可继续手动确认关系。',true);}
 finally{plannerBusy=false;plannerButtons();}
});
$('mechanism').addEventListener('input',()=>{documentProof=null;});
['equipment','goal','mechanism','timeColumn','labelColumn','contextColumn','observable'].forEach(id=>$(id).addEventListener('input',()=>{clearPlanner();clearHypotheses();setStatus('plannerStatus','');}));
$('channels').addEventListener('input',()=>{clearPlanner();clearHypotheses();setStatus('plannerStatus','');});
['relationKind','relationDriver','relationResponse'].forEach(id=>$(id).addEventListener('change',clearProof));
plannerStatus();
function renderAudit(data){
  const p=data.plan;$('auditPanel').hidden=false;$('roleRows').replaceChildren();
  p.role_rows.forEach(r=>{const tr=document.createElement('tr');cell(tr,roles[r.role]);cell(tr,r.rows);cell(tr,(r.start_time??'—')+' ～ '+(r.end_time??'—'));cell(tr,r.normal+' / '+r.abnormal+' / '+r.unknown);cell(tr,r.embargo_excluded);$('roleRows').append(tr);});
  $('messages').replaceChildren();p.blockers.forEach(t=>{const x=document.createElement('p');x.className='dd-message dd-error';x.textContent=t;$('messages').append(x);});p.warnings.forEach(t=>{const x=document.createElement('p');x.className='dd-message';x.textContent=t;$('messages').append(x);});
  setStatus('auditSummary',(p.blockers.length?'暂不可冻结：':'数据检查通过，等待人工确认：')+' 采样间隔中位数 '+p.sampling_interval_s.median.toPrecision(4)+' 秒；隔离排除 '+p.excluded_embargo_rows+' 行。',!!p.blockers.length);
  $('normalConfirmed').checked=false;$('freeze').disabled=true;setStatus('freezeStatus','');
  if (window.AASDetectionTabs.current === 'configure') window.AASDetectionTabs.select('review',true);
}
$('file').addEventListener('change',()=>{reset();$('sheetWrap').hidden=true;$('sheet').replaceChildren();$('csvOptions').hidden=!$('file').files[0]||!$('file').files[0].name.toLowerCase().endsWith('.csv');$('inspect').disabled=!$('file').files[0];setStatus('fileStatus','请点击检查文件。');});
['encoding','delimiter','sheet'].forEach(id=>$(id).addEventListener('change',()=>{reset();setStatus('fileStatus','格式已修改，请重新检查文件。');}));
async function inspectFile(){if(busy)return;busy=true;$('inspect').disabled=true;reset();const version=revision;setStatus('fileStatus','正在读取原始文件…');try{
  const d=await upload('inspect',{format:options()});if(version!==revision)return;
  if(d.status==='SELECT_SHEET'){$('sheetWrap').hidden=false;select($('sheet'),d.format.sheets,'请选择工作表');setStatus('fileStatus','工作簿含多个工作表，请选择后重新检查。');}
  else{inspected=d;if(d.format.format==='xlsx'){$('sheetWrap').hidden=false;select($('sheet'),d.format.sheets);$('sheet').value=d.format.sheet;}else{$('encoding').value=d.format.encoding;$('delimiter').value=d.format.delimiter==='\t'?'tab':d.format.delimiter;}renderInspect(d);return d;}
}catch(e){if(version===revision)setStatus('fileStatus',e.message,true);}finally{busy=false;$('inspect').disabled=!$('file').files[0];}}
$('inspect').addEventListener('click',inspectFile);
$('config').addEventListener('input',invalidate);
['timeColumn','labelColumn','contextColumn'].forEach(id=>$(id).addEventListener('change',()=>{updateChannelAvailability();updateRelationChoices();invalidate();}));
$('timeMode').addEventListener('change',()=>$('timezoneWrap').hidden=$('timeMode').value!=='iso8601');
async function auditConfig(){if(busy||!inspected)return;busy=true;$('audit').disabled=true;invalidate();const version=revision;try{
  const cfg=config();verifyWorkbenchConfig(cfg);
  const metadata={format:inspected.format,source_sha256:inspected.source_sha256,config:cfg};
  if(workbenchContext)metadata.workbench_project=workbenchContext.binding;
  const r=await upload('audit',metadata);if(version!==revision)return;last={metadata,result:r};renderAudit(r);return r;
}catch(e){if(version!==revision)return;$('auditPanel').hidden=false;setStatus('auditSummary',e.message,true);$('roleRows').replaceChildren();$('messages').replaceChildren();window.AASDetectionTabs?.select('review',true);}finally{busy=false;$('audit').disabled=false;}}
$('config').addEventListener('submit',event=>{event.preventDefault();auditConfig();});
$('normalConfirmed').addEventListener('change',()=>{$('freeze').disabled=busy||!last||last.result.status!=='REVIEW_REQUIRED'||!$('normalConfirmed').checked;});
async function freezeConfig(){if(busy||!last||!$('normalConfirmed').checked)return;busy=true;$('freeze').disabled=true;const version=revision;const frozenMetadata={...last.metadata,plan_sha256:last.result.plan_sha256,normal_confirmed:true};setStatus('freezeStatus','正在核对哈希并保存…');try{
  const r=await upload('freeze',frozenMetadata);
  if(version===revision){
    frozenRevision=version;
    setStatus('freezeStatus','已冻结。项目编号：'+r.id+'。尚未训练模型。');
  }
  await refresh();if(version===revision){openedProjectEpoch++;await showProject(r);return r;}
}catch(e){if(version===revision)setStatus('freezeStatus',e.message,true);}finally{busy=false;$('freeze').disabled=!last||last.result.status!=='REVIEW_REQUIRED'||!$('normalConfirmed').checked;}}
$('freeze').addEventListener('click',freezeConfig);
window.AASDetectionInput={inspectFile,auditConfig,freezeConfig};
function showProject(r){const p=r.plan;const div=$('savedDetail');div.hidden=false;div.replaceChildren();const h=document.createElement('h3');h.textContent=p.config.equipment+' · 已冻结数据方案';div.append(h);const info=document.createElement('p');info.textContent=p.source.filename+' · '+p.source_rows+' 行 · 冻结时尚未训练';div.append(info);
  const text=document.createElement('pre');const prov=p.config.planner_provenance;text.textContent=(prov?'机理来源：'+prov.provider+' / '+prov.model+'（人工确认，未认证物理真实性）\n依据：'+prov.evidence.map(e=>e.text).join(' ｜ ')+'\n':'')+'检测需求：'+p.config.goal+'\n设备机理：'+p.config.mechanism+'\n时间隔离：'+p.config.embargo_seconds+' 秒\n'+p.role_rows.map(x=>roles[x.role]+'：'+x.rows+' 行，'+x.start_time+' ～ '+x.end_time).join('\n')+'\n机理关系：'+(p.config.relation?p.config.relation.response+' ← '+p.config.relation.driver:'仅数据驱动')+'\n源文件 SHA-256：'+p.source.sha256;div.append(text);const source=p.workbench_project;
  setStatus('comparisonFileInfo',p.config.equipment+' · '+p.source.filename+' · '+p.source_rows+' 行');
  const matching=!requestedWorkbenchId||requestedWorkbenchId===source?.project_id;
  document.dispatchEvent(new CustomEvent('aas-detection-project-opened',{detail:r.plan}));
  const ready=window.AASDiagnosticRun?.open(r.id,matching?source:null,returnToProject);
  window.AASDetectionTabs.select('compare',true);
  return ready;
}
async function openFrozenProject(id){
  const e=++openedProjectEpoch;
  window.AASDiagnosticRun?.close();$('savedDetail').hidden=true;
  try{
    const frozen=await api('/api/v2/diagnostic-design/project?id='+encodeURIComponent(id));
    if(e===openedProjectEpoch)showProject(frozen);
  }catch(err){
    if(e===openedProjectEpoch){
      setStatus('projects',err.message,true);
      window.AASDetectionTabs.select('projects',true);
    }
  }
}
async function refresh(){try{const r=await api('/api/v2/diagnostic-design/projects');$('projects').replaceChildren();if(!r.projects.length){$('projects').textContent='还没有设计项目。';return;}
  r.projects.forEach(p=>{const row=document.createElement('div');row.className='dd-project';const info=document.createElement('div');const name=document.createElement('strong');name.textContent=p.equipment;const sub=document.createElement('small');sub.textContent=p.filename+' · '+p.created_utc;info.append(name,sub);const open=document.createElement('button');open.textContent='查看';open.addEventListener('click',()=>openFrozenProject(p.id));const del=document.createElement('button');del.textContent='删除';del.addEventListener('click',async()=>{if(!confirm('删除此冻结方案？未被其他方案引用的原始文件也会删除。'))return;try{await api('/api/v2/diagnostic-design/delete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({id:p.id,confirm:true})});openedProjectEpoch++;$('savedDetail').hidden=true;if(window.AASDiagnosticRun)window.AASDiagnosticRun.close();await refresh();}catch(e){setStatus('projects',e.message,true);}});row.append(info,open,del);$('projects').append(row);});
}catch(e){setStatus('projects',e.message,true);}}
$('refresh').addEventListener('click',refresh);refresh();

function renderSourceProject(saved,applied=false){
  const d=saved.design.baseline_prefill;
  workbenchContext={binding:{project_id:saved.project_id,revision:saved.revision,
    design_binding_sha256:saved.design.binding_sha256},prefill:d,applied};
  mechanismPrefill=d;
  $('mechanismPrefillNote').textContent='先选择遥测文件，再点击“带入已审核参量”。刷新后请重新选择文件。完成比较后，可将结果保存到此项目。';
  $('mechanismPrefillSummary').textContent='机理分析项目「'+saved.equipment+'」 · 版本 '+saved.revision+' · '+d.observations.map(o=>o.name+'（'+o.unit+'）').join(' → ');
  $('applyMechanismPrefill').disabled=!inspected;
  const report=$('savedSourceReport');
  report.hidden=!saved.detection_report;
  if(saved.detection_report)report.href='diagnostic-design.html?project='+encodeURIComponent(saved.detection_report.detection_project_id);
  setStatus('mechanismPrefillStatus','');
  updateTelemetryExample(saved);
}

async function loadSourceProject(id,version){
  const validId=/^[a-f0-9]{32}$/.test(id);
  requestedWorkbenchId=id||'invalid';
  $('mechanismPrefillPanel').hidden=false;
  $('mechanismPrefillNote').textContent='';
  $('discardMechanismPrefill').disabled=true;
  $('returnToMechanismProject').hidden=!validId;
  if(validId){
    $('returnToMechanismProject').onclick=()=>returnToProject(id);
    $('mechanismRouteLink').href='index.html#mechanism-workbench?project='+id;
  }
  updateTelemetryExample({});
  setStatus('mechanismPrefillStatus','正在读取来源项目…');
  try{
    if(!validId||!Number.isSafeInteger(version)||version<1)throw new Error('项目链接不完整。请从机理分析项目重新进入。');
    const saved=await api('/api/v2/diagnostic-design/mechanism-workbench/project?id='+encodeURIComponent(id));
    if(saved.project_id!==id||saved.revision!==version||!saved.design?.baseline_prefill)
      throw new Error('项目已更新，或当前版本没有已审核的设计。请返回机理分析项目，核对后再继续检测。');
    renderSourceProject(saved);
    sourceAddress(id,version);
  }catch(err){
    setStatus('mechanismPrefillStatus',err.message,true);
  }finally{
    $('discardMechanismPrefill').disabled=false;
  }
}

// Tabs left open on P2/P3 can still carry a one-time suggestion. New
// project links use only the saved ID/revision and fetch the design anew.
function readLegacyPrefill(){
  try{
    const key='aas.mechanism.baseline.prefill.v1',raw=sessionStorage.getItem(key);
    sessionStorage.removeItem(key);
    if(!raw||raw.length>16000)return null;
    const packet=JSON.parse(raw),d=packet.data;
    if(!Number.isFinite(packet.created)||Date.now()-packet.created>600000||packet.created>Date.now()+1000||
      !d||d.schema!=='AAS-WORKBENCH-BASELINE-PREFILL/1'||d.baseline_only!==true||d.execution_authorized!==false||
      d.relation_auto_applied!==false||!/^[0-9a-f]{64}$/.test(d.design_binding_sha256)||
      !/^[0-9a-f]{64}$/.test(d.reviewed_plan_sha256)||typeof d.equipment!=='string'||!d.equipment||d.equipment.length>120||
      typeof d.goal!=='string'||!d.goal||d.goal.length>1200||typeof d.mechanism_note!=='string'||
      !d.mechanism_note||d.mechanism_note.length>2400||!Array.isArray(d.observations)||d.observations.length!==2||
      !d.observations.every(o=>o&&typeof o.name==='string'&&o.name&&o.name.length<=128&&typeof o.unit==='string'&&o.unit&&o.unit.length<=40)||
      d.observations[0].name===d.observations[1].name||
      !['time_column','label_column','context_column'].every(k=>typeof d[k]==='string'&&d[k].length<=128)||!d.time_column)return null;
    return packet;
  }catch(_){return null;}
}
async function readMechanismPrefill(){
  const params=new URLSearchParams(location.search),packet=readLegacyPrefill();
  if(params.has('source')||params.has('revision')){
    await loadSourceProject(params.get('source'),Number(params.get('revision')));
  }else if(!params.has('project')&&packet){
    if('project_id' in packet||'project_revision' in packet){
      await loadSourceProject(packet.project_id,packet.project_revision);
    }else{
      const d=packet.data;
      mechanismPrefill=d;$('mechanismPrefillPanel').hidden=false;
      $('mechanismPrefillSummary').textContent=d.equipment+' · '+d.observations.map(o=>o.name+'（'+o.unit+'）').join(' → ')+'。请先检查遥测文件。';
      $('applyMechanismPrefill').disabled=!inspected;
      updateTelemetryExample({});
    }
  }
}
document.addEventListener('aas-project-report-saved',event=>{
  const saved=event.detail;
  if(!workbenchContext||saved.project_id!==requestedWorkbenchId||
     saved.design?.binding_sha256!==workbenchContext.binding.design_binding_sha256)return;
  renderSourceProject(saved,workbenchContext.applied);
  sourceAddress(saved.project_id,saved.revision);
});
$('discardMechanismPrefill').addEventListener('click',()=>{
  requestedWorkbenchId=workbenchContext=mechanismPrefill=null;
  sourceAddress(null);invalidate();$('mechanismPrefillPanel').hidden=true;
  $('mechanismRouteLink').href='index.html#mechanism-workbench';
  updateTelemetryExample(null);
});
$('applyMechanismPrefill').addEventListener('click',()=>{
  if(!inspected||!mechanismPrefill)return;
  const d=mechanismPrefill,columns=new Map(inspected.columns.map(c=>[c.name,c]));
  const reserved=[d.time_column,d.label_column,d.context_column].filter(Boolean);
  const missing=reserved.filter(k=>!columns.has(k)).concat(d.observations.filter(o=>!columns.get(o.name)?.suggested_observation||reserved.includes(o.name)).map(o=>o.name));
  if(missing.length||new Set(reserved).size!==reserved.length){setStatus('mechanismPrefillStatus','当前文件与审核参量不一致：'+missing.join('、')+'。未修改表单，请核对文件。',true);return;}
  $('equipment').value=d.equipment;$('goal').value=d.goal;$('mechanism').value=d.mechanism_note;
  $('timeColumn').value=d.time_column;$('labelColumn').value=d.label_column;$('contextColumn').value=d.context_column;
  $('timeMode').value=d.time_column.toLowerCase().endsWith('_ms')?'milliseconds':/timestamp|utc|时间戳/i.test(d.time_column)?'iso8601':'seconds';
  $('timezone').value='';$('timezoneWrap').hidden=$('timeMode').value!=='iso8601';
  updateChannelAvailability();
  for(const c of $('channels').querySelectorAll('input[type=checkbox]')){
    const o=d.observations.find(x=>x.name===c.dataset.name);c.checked=!!o&&!c.disabled;
    if(o){const u=[...$('channels').querySelectorAll('[data-unit-for]')].find(x=>x.dataset.unitFor===o.name);u.value=o.unit;}
  }
  $('relationKind').value='';refreshRelation();updateRelationChoices();$('observable').checked=false;
  clearDocumentResults();clearPlanner();clearHypotheses();invalidate();
  if(workbenchContext)workbenchContext.applied=true;
  else{mechanismPrefill=null;$('applyMechanismPrefill').disabled=true;}
  setStatus('mechanismPrefillStatus','已带入设备、目标及两个审核参量。未确认观测、未应用机理特征、未启动训练；请继续核对并确认数据。');
  window.AASDetectionTabs.select('configure',true);
});
readMechanismPrefill().then(()=>{
  const id=new URLSearchParams(location.search).get('project');
  if(id&&/^[0-9a-f]{32}$/.test(id))openFrozenProject(id);
});

$('file').disabled=false;
if($('file').files.length)$('file').dispatchEvent(new Event('change'));
})();
