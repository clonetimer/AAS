(()=>{'use strict';
const $=id=>document.getElementById(id);
const API='/api/v2/diagnostic-design/mechanism-workbench/';
const FAMILY={tracking_difference:'跟踪偏差',affine_response:'线性响应',lagged_response:'动态滞后',saturation:'静态饱和',hysteresis:'迟滞',context_dependent:'工况依赖',unknown:'未明确机理'};
const SCOPE={all:'全适用范围',conditional:'条件约束',lagged:'动态响应',unknown:'适用范围待核对'};
const TASK={review_hypothesis:'核对候选机理及来源',review_conflicting_evidence:'核对冲突证据',review_shared_observations:'统一核对观测条件',prepare_relation_reference:'准备正常参照数据',prepare_offline_solver_inputs:'准备离线求解器输入',review_missing_solver:'补充审核过的求解器',review_joint_discrimination:'审核联合机理辨识方案'};
const CHECK={verify_channel_direction_and_units:'核对参量方向和单位',verify_normal_reference_and_context:'确认正常参照与适用工况',separate_train_validation_calibration:'隔离训练、校准与验证场景',exclude_labels_final_and_hidden_truth:'排除标签、最终留出和隐藏真值',review_both_solver_contracts:'审核两种求解器',identical_heldout_scenarios:'采用相同独立验证场景',family_specific_admission_before_comparison:'先通过各机理的独立准入检查',truth_free_simulation_bank_and_budget:'准备无隐藏真值的仿真样本及预算',time_aligned_command_measurement:'同步指令和测量',same_engineering_unit:'相同工程单位',normal_input_output_pairs:'正常输入输出样本',input_range:'覆盖输入范围',time_history:'完整时间序列',sampling_interval:'真实采样间隔',lagged_input_output_pairs:'滞后输入输出样本',monotonic_input_output_sweeps:'单调升降程输入输出',lower_and_upper_plateau_coverage:'覆盖上下饱和平台',linear_interior:'覆盖线性区间',up_down_sweep_history:'升降程历史',direction_of_travel:'运动方向',context_labels:'工况标识',stratified_normal_replay:'分工况正常回放',operator_defined_observables:'人工确认观测量',tracking_error:'跟踪误差',linear_residual:'线性残差',lag_response:'动态响应',saturation_plateau:'饱和平台',directional_hysteresis:'方向相关迟滞',context_shift:'工况变化'};
let epoch=0,draft=null,request=null,review=null,busy=false,reviewEpoch=0,reviewRequest=null;
let algorithmEpoch=0,algorithmBusy=false,algorithmResult=null;
let replayEpoch=0,replayMode=null,replayText='',replayRequest=null,replayPreview=null,evidenceResult=null,replayBusy=false;
let savedProject=null,pendingProjectId=null,savedSignature='',projectBusy=false,projectListRequest=0;
const panels={review:'reviewPanel', plan:'planPanel', evidence:'evidenceControls', design:'algorithmControls'};
const tabs=window.AASWorkbenchTabs.create($('mechanismTabs'), key => key==='source'||(panels[key] && !$(panels[key]).hidden));
let exampleDeclarations=false;
function syncTabs(){
  tabs.refresh('source');
  $('goEvidence').disabled=$('evidenceControls').hidden;
  $('goDesign').disabled=$('algorithmControls').hidden;
}
$('goEvidence').addEventListener('click',()=>tabs.select('evidence',true));
$('goDesign').addEventListener('click',()=>tabs.select('design',true));
const STAGE={DRAFT:'资料草稿',REVIEWED:'已审核机理',EVIDENCE_READY:'已完成证据规划',DESIGN_READY:'已生成算法需求',DETECTION_REPORTED:'已关联检测报告'};
function status(id,message,error=false,technical=''){
  const line=$(id);
  line.textContent=message;line.classList.toggle('dd-error',error);
  if(line.nextElementSibling?.dataset.detailsFor===id)line.nextElementSibling.remove();
  if(technical){
    const details=document.createElement('details');details.dataset.detailsFor=id;
    text(details,'summary','技术详情');p(details,technical,'dd-note');
    line.after(details);
  }
}
function p(parent,text,cls){const el=document.createElement('p');el.textContent=text;if(cls)el.className=cls;parent.append(el);return el;}
function text(parent,tag,value){const el=document.createElement(tag);el.textContent=value;parent.append(el);return el;}
function options(el,rows,blank){el.replaceChildren();if(blank){const o=document.createElement('option');o.value='';o.textContent=blank;el.append(o);}for(const row of rows){const o=document.createElement('option');o.value=row[0];o.textContent=row[1];el.append(o);}}
function invalidate(){epoch++;reviewEpoch++;draft=null;request=null;review=null;reviewRequest=null;resetEvidence();resetAlgorithm();$('reviewPanel').hidden=true;$('planPanel').hidden=true;syncTabs();$('confirm').checked=false;$('suggestion').replaceChildren();status('inputStatus','');}
function clearReviewedPlan(){
  reviewEpoch++;review=null;reviewRequest=null;resetEvidence();resetAlgorithm();
  $('planPanel').hidden=true;syncTabs();status('planStatus','');buttons();
}
function invalidateReview(){$('confirm').checked=false;clearReviewedPlan();}
function channel(name='',unit=''){const row=document.createElement('div');row.className='mw-channel';const n=document.createElement('input'),u=document.createElement('input'),b=document.createElement('button');n.value=name;n.maxLength=128;n.required=true;n.placeholder='参量名称';n.setAttribute('aria-label','参量名称');u.value=unit;u.maxLength=40;u.required=true;u.placeholder='单位';u.setAttribute('aria-label','工程单位');b.type='button';b.textContent='删除';b.addEventListener('click',()=>{if($('channels').children.length<=2)return;row.remove();invalidateInput();});row.append(n,u,b);$('channels').append(row);}
function buttons(){const group=draft&&draft.groups.find(g=>g.id===$('pair').value);const action=$('action').value;$('makePlan').disabled=busy||!group||!$('confirm').checked||!(action==='COMPARE'&&group.candidates.length>=2||action==='FOCUS'&&$('focus').value);$('suggest').disabled=busy||!draft||draft.groups.length!==1||!group||group.candidates.length<2||group.candidates.length>3;projectButtons();}
function pairChanged(){const g=draft&&draft.groups.find(g=>g.id===$('pair').value);options($('focus'),g?g.candidates.map(c=>[c.id,c.id+' · '+(FAMILY[c.family]||c.family)]):[],'请选择');$('action').value='';$('focusWrap').hidden=true;$('pairNote').textContent=g?'本次保留该参量对的全部 '+g.candidates.length+' 个候选；其余参量对不会被判定为无关。':'请选择本次人工审核的参量对。';$('suggestion').replaceChildren();status('suggestStatus','');invalidateReview();}
function currentInput(){
  const observations=[...$('channels').children].map(row=>{
    const [name,unit]=row.querySelectorAll('input');
    return {name:name.value.trim(),unit:unit.value.trim()};
  });
  return {schema:'AAS-MECHANISM-WORKBENCH-REQUEST/1',document:$('documentText').value,authorized:$('authorized').checked,
    metadata:{equipment:$('equipment').value.trim(),goal:$('goal').value.trim(),observations,
      time_column:$('timeColumn').value.trim(),label_column:$('labelColumn').value.trim(),
      context_column:$('contextColumn').value.trim(),observable_confirmed:$('observable').checked}};
}
function collect(){
  const data=currentInput(),obs=data.metadata.observations;
  if(obs.length<2||obs.length>24||obs.some(x=>!x.name||!x.unit)||new Set(obs.map(x=>x.name)).size!==obs.length)
    throw Error('请输入2～24个不同参量及工程单位');
  return data;
}
async function apiResponse(op,payload){
  const params={credentials:'same-origin',cache:'no-store'};
  if(payload!==undefined)Object.assign(params,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(payload)});
  const response=await fetch(API+op,params);
  if(response.status===401){window.top.location.href='/';throw Error('会话已过期');}
  if(!response.ok){
    const data=await response.json();
    const err=Error(data.error||'请求失败');err.status=response.status;throw err;
  }
  return response;
}
async function api(op,payload){return (await apiResponse(op,payload)).json();}
function renderDraft(d,selectedGroup=null){
  const ready=d.status==='READY_FOR_OPERATOR_REVIEW';
  $('reviewPanel').hidden=false;$('candidateList').replaceChildren();
  $('reviewControls').hidden=!ready;$('clarifyActions').hidden=ready;
  status('reviewStatus',ready?'已找到 '+d.groups.length+' 组参量关系。请核对原文，再选择本次研究范围。':
    d.groups.length?'找到的关系仍有待核对，尚不能生成审核计划。':'这份资料还不足以确定两个参量之间的关系。');
for(const g of d.groups){const card=document.createElement('div');card.className='mw-group';text(card,'h3',g.driver.name+'（'+g.driver.unit+'） → '+g.response.name+'（'+g.response.unit+'）');for(const c of g.candidates){const el=document.createElement('div');el.className='mw-candidate';text(el,'strong',c.id+' · '+(FAMILY[c.family]||c.family));p(el,'适用范围：'+(SCOPE[c.scope]||c.scope)+(c.support_status==='TEXT_SUPPORTED'?'；有原文依据':'；需解决证据冲突'),'dd-note');for(const e of c.evidence)p(el,e.id+'：'+e.text,'mw-evidence');for(const e of c.contradictions)p(el,'冲突 '+e.id+'：'+e.text,'mw-evidence');card.append(el);} $('candidateList').append(card);}
if(!ready){
  const list=$('candidateList');
  p(list,'请补充说明书中能回答这些问题的原文：哪个量是输入，哪个量随它变化？这种关系在哪些工况下成立？');
  if(!d.units_confirmed)p(list,'请补充各参量的工程单位。');
  if(d.groups.length)p(list,'请逐项核对上方引用的原文，特别是适用条件或说法相冲突的段落。');
  const reasons=new Map();
  for(const item of d.source.rejections||[]){
    const key=(item.source_id||(item.source_ids||[]).join('、'))+' '+item.reason;
    reasons.set(key,item);
  }
  if(reasons.size){
    const details=document.createElement('details');
    text(details,'summary','查看原文核对详情');
    for(const item of reasons.values()){
      const source=item.source_id||(item.source_ids||[]).join('、');
      const labels={DIRECTION_OR_MAPPING_AMBIGUOUS:'尚不能确定输入和响应',UNSUPPORTED_FAMILY:'当前工作台尚不支持这种关系'};
      p(details,'原文 '+source+'：'+(labels[item.reason]||'请核对关系、条件或相互冲突的描述。'),'dd-note');
    }
    list.append(details);
  }
  return;
}
options($('pair'),d.groups.map(g=>[g.id,g.driver.name+' → '+g.response.name]),'请选择');if(selectedGroup||d.groups.length===1)$('pair').value=selectedGroup||d.groups[0].id;pairChanged();}
function reviewFields(){return {reviewed_input_sha256:draft.input_sha256,reviewed_source_sha256:draft.source_receipt_sha256};}
function describe(t){return t.id+'　'+(TASK[t.kind]||t.kind)+'（'+t.candidate_ids.join('、')+'）'+(t.depends_on.length?'；先完成 '+t.depends_on.join('、'):'');}
function reqs(t){return (t.requirements||[]).map(k=>CHECK[k]||k);}
function renderPlan(r){$('planPanel').hidden=false;const mode=r.binding.action==='FOCUS'?'重点研究 '+r.binding.focus_candidate_id+'，保留竞争假设':'比较竞争机理';$('planSummary').textContent=r.group.driver.name+' → '+r.group.response.name+'；'+mode+'。'+(r.other_groups.length?'其余 '+r.other_groups.length+' 组参量关系尚未审核。':'本次范围仅限此参量对。');$('requirements').replaceChildren();for(const c of r.group.candidates){const el=document.createElement('div');el.className='mw-group';text(el,'strong',c.id+' · '+FAMILY[c.family]);p(el,'需要：'+c.simulator_contract.inputs.map(k=>CHECK[k]||k).join('；'));p(el,'区分信号：'+c.simulator_contract.outputs.map(k=>CHECK[k]||k).join('；'),'dd-note');$('requirements').append(el);}
$('tasks').replaceChildren();for(const t of r.review_plan.tasks){const li=document.createElement('li');text(li,'strong',describe(t));if(reqs(t).length)p(li,reqs(t).join('；'),'dd-note');$('tasks').append(li);}
$('handoff').textContent=r.competition_handoff?(r.competition_handoff.competition_result.numerical_adapter_available?'可以规划下一项观测。请准备独立的仿真回放和观测预算；已有遥测时也可以直接准备检测。':'已保留竞争机理。当前组合暂不能自动计算下一项观测，可根据计划继续收集资料。'):'可按计划中的清单核对资料和准备检测数据。';}
function readable(r){const lines=['# 机理分析与观测规划（人工审核计划）','',r.metadata.equipment,'目标：'+r.metadata.goal,'参量对：'+r.group.driver.name+' ('+r.group.driver.unit+') → '+r.group.response.name+' ('+r.group.response.unit+')','研究方式：'+(r.binding.action==='COMPARE'?'比较竞争机理':'重点研究 '+r.binding.focus_candidate_id),'','## 候选与依据'];for(const c of r.group.candidates){lines.push('- '+c.id+' '+FAMILY[c.family]+'；'+(SCOPE[c.scope]||c.scope));for(const e of c.evidence)lines.push('  - '+e.id+' '+e.text);lines.push('  - 数据要求：'+c.simulator_contract.inputs.map(k=>CHECK[k]||k).join('；'));}
lines.push('','## 审核任务');for(const t of r.review_plan.tasks){lines.push('- '+describe(t));if(reqs(t).length)lines.push('  - '+reqs(t).join('；'));}lines.push('','## 范围与限制','未审核的其他参量对：'+(r.other_groups.map(g=>g.driver.name+' → '+g.response.name).join('；')||'无其他已提取参量对'),'不代表故障根因、完整目标覆盖或物理真实性。未执行实验或训练。','审核回执 SHA-256：'+r.binding_sha256);return lines.join('\n')+'\n';}
function download(filename,content,type){const url=URL.createObjectURL(content instanceof Blob?content:new Blob([content],{type}));const a=document.createElement('a');a.href=url;a.download=filename;document.body.append(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);}
function invalidateInput(){
  status('mechanismCaseStatus','');
  if(exampleDeclarations){
    $('authorized').checked=false;
    $('observable').checked=false;
    exampleDeclarations=false;
  }
  invalidate();
}
$('inputs').addEventListener('input',event=>{
  if(event.target===$('authorized')||event.target===$('observable'))invalidate();
  else invalidateInput();
});
$('addChannel').addEventListener('click',()=>{if($('channels').children.length<24){channel();invalidateInput();}});
$('editMechanismSource').addEventListener('click',()=>{
  tabs.select('source');
  $('documentText').focus();
});
function useExample(run){
  if(busy||projectBusy||algorithmBusy||replayBusy||!canDiscardChanges())return;
  startBlankProject();
  $('projectTools').open=false;
  $('equipment').value=mechanismExample.equipment;
  $('goal').value='调查 response_y 在输入变化后的响应。';
  $('documentText').value=mechanismExample.document;
  $('timeColumn').value='time_s';$('contextColumn').value='mode';$('labelColumn').value='label';
  $('channels').replaceChildren();for(const o of mechanismExample.observations)channel(o.name,o.unit);
  // These declarations only apply to the bundled, synthetic document and signals.
  exampleDeclarations=run;
  $('authorized').checked=run;
  $('observable').checked=run;
  status('inputStatus',run?'正在分析合成执行器资料…':'已载入示例。核对参量后，点击「提取候选机理」。');
  projectButtons();
  status('mechanismCaseStatus',run?'正在提取案例中的候选原因…':'资料已载入，可在下方查看或修改。');
  if(run)$('inputs').requestSubmit();
}
$('example').addEventListener('click',()=>useExample(false));
$('runMechanismExample').addEventListener('click',()=>useExample(true));
$('inputs').addEventListener('submit',async event=>{
  event.preventDefault();
  if(busy)return;
  invalidate();
  const e=epoch;
  try{
    request=collect();busy=true;buttons();$('analyze').disabled=true;
    status('inputStatus','正在本机提取原文依据…');
    const result=await api('analyze',request);
    if(e!==epoch)return;
    status('mechanismCaseStatus','');
    draft=result;renderDraft(result);syncTabs();tabs.select('review',true);
    status('inputStatus',result.status==='READY_FOR_OPERATOR_REVIEW'?'已提取候选机理。':'请补充资料，或保存草稿后单独检测。',false,'本机提取，模型调用 0 次。');
  }catch(err){
    if(e===epoch){
      status('inputStatus',err.message,true);
      if(exampleDeclarations)status('mechanismCaseStatus',err.message,true);
    }
  }finally{
    busy=false;$('analyze').disabled=false;buttons();
  }
});
$('pair').addEventListener('change',pairChanged);$('action').addEventListener('change',()=>{$('focusWrap').hidden=$('action').value!=='FOCUS';$('focus').value='';invalidateReview();});$('focus').addEventListener('change',invalidateReview);$('confirm').addEventListener('change',clearReviewedPlan);
$('suggest').addEventListener('click',async()=>{if(!draft||busy)return;const e=epoch;busy=true;buttons();status('suggestStatus','正在请求本机模型的研究方向建议…');try{const data=await api('suggest',{...request,...reviewFields()});if(e!==epoch)return;const s=data.suggestion;$('suggestion').replaceChildren();const ids=s.focus_candidate_ids||[];const label=s.action==='COMPARE'?'建议比较竞争机理':s.action==='FOCUS'?'建议重点研究 '+ids.join('、'):'暂不能确定研究方向，请人工选择或补充信息';p($('suggestion'),label+'。这不是机理证据。','dd-note');status('suggestStatus','模型调用 '+s.generation_calls+' 次；输入/输出 Token：'+(s.usage.input_tokens??'未知')+' / '+(s.usage.output_tokens??'未知')+'。未自动采用。');}catch(err){if(e===epoch)status('suggestStatus',err.message,true);}finally{busy=false;buttons();}});
$('makePlan').addEventListener('click',async()=>{if(busy||!draft||!$('confirm').checked)return;clearReviewedPlan();const e=epoch,q=reviewEpoch;busy=true;buttons();status('planStatus','正在重新校验原文和审核选择…');try{const rr={...request,...reviewFields(),group_id:$('pair').value,action:$('action').value,focus_candidate_id:$('action').value==='FOCUS'?$('focus').value:null,operator_review_confirmed:true};const r=await api('review',rr);if(e!==epoch||q!==reviewEpoch)return;review=r;reviewRequest=rr;renderPlan(r);openEvidence(r);openAlgorithm(r);syncTabs();tabs.select('plan',true);status('planStatus','已生成审核计划，可继续准备观测或检测数据。',false,'模型调用 0 次，未执行实验。');}catch(err){if(e===epoch&&q===reviewEpoch)status('planStatus',err.message,true);}finally{busy=false;buttons();}});
$('downloadText').addEventListener('click',()=>{if(review)download('机理分析与观测计划.md',readable(review),'text/markdown;charset=utf-8');});
$('downloadJson').addEventListener('click',()=>{if(review)download('mechanism-review.json',JSON.stringify(review,null,2),'application/json');});

const CSV_COLUMNS=['role','scenario_id','experiment_id','sweep_direction','time_s','input','output','initial_input','initial_output','repeats','unit_cost','driver_name','driver_unit','response_name','response_unit'];
const ROLE={TRAIN:'训练',VALIDATION:'验证',CALIBRATION:'校准回放',PROBE:'前瞻候选'};
const VALIDATION_LABEL={
  DISTRIBUTION_SHIFT_SUSPECTED_REVIEW_REQUIRED:'验证场景可能存在分布变化，需要审核',
  SUPPORTED_SATURATION_PREDICTIVE_GAIN:'饱和模型通过本族预测增益检查',
  SUPPORTED_PREDICTIVE_GAIN:'通过本族预测增益检查',
  PROVISIONAL_PREDICTIVE_GAIN_SMALL_N:'验证场景偏少，预测增益仅为初步证据'
};
const CROSS_LABEL={
  ONLY_ONE_CANDIDATE_PASSES_WITHIN_FAMILY_GATES_NOT_CROSS_FAMILY_IDENTIFIED:'仅一个模型通过本族检查，尚不能确定跨机理优胜者',
  NO_CANDIDATE_PASSES_WITHIN_FAMILY_GATES:'没有模型通过本族检查',
  MULTIPLE_CANDIDATES_NOT_DISCRIMINATED:'多个候选尚不能有效区分',
  CROSS_FAMILY_WINNER_SEPARATED:'当前配对验证中存在可区分的模型优势，仍不代表真实物理机理'
};
const num=x=>typeof x==='number'&&Number.isFinite(x)?Number(x.toPrecision(6)).toString():'—';
function replayButtons(){
  $('replayPreview').disabled=replayBusy||!review||!reviewRequest||!replayMode||!$('replayAuthorized').checked;
  $('replayRun').disabled=replayBusy||!replayPreview||!replayPreview.runtime_files_available||!$('replayConfirm').checked;
  projectButtons();
}
function clearPreview(){
  replayEpoch++;replayRequest=null;replayPreview=null;evidenceResult=null;
  $('replayReview').hidden=true;$('evidenceResult').hidden=true;$('replayConfirm').checked=false;
  status('replayStatus','');replayButtons();
}
function resetEvidence(){
  clearPreview();replayMode=null;replayText='';$('replayFile').value='';$('replayAuthorized').checked=false;
  $('replayDelay').value='3';$('replayBudget').value='2';
  $('evidencePanel').hidden=true;$('evidenceControls').hidden=true;$('replaySource').textContent='尚未选择仿真回放。';replayButtons();
}
function openEvidence(r){
  resetEvidence();$('evidencePanel').hidden=false;
  const ready=r.binding.action==='COMPARE'&&r.competition_handoff?.competition_result?.numerical_adapter_available===true;
  $('evidenceScope').textContent=ready?'已审核同一参量对：'+r.group.driver.name+' ('+r.group.driver.unit+') → '+r.group.response.name+' ('+r.group.response.unit+')。':'当前只支持已审核的动态滞后与静态双侧饱和竞争比较。其他机理保留审核计划，不强行数值求解。';
  $('evidenceControls').hidden=!ready;
  $('replayDemo').hidden=!(ready&&mechanismExample.matches(currentInput())&&r.group.driver.name==='command_u'&&r.group.response.name==='response_y');$('downloadReplayExample').hidden=$('replayDemo').hidden;
}
function csvCell(v){return '"'+String(v).replace(/"/g,'""')+'"';}
$('replayTemplate').addEventListener('click',()=>{
  if(!review)return;
  const pair=[review.group.driver.name,review.group.driver.unit,review.group.response.name,review.group.response.unit];
  const rows=[['TRAIN','train_01','','INCREASING','','','','','','','',...pair],['VALIDATION','validation_01','','DECREASING','','','','','','','',...pair],['CALIBRATION','calibration_01','cal_01','INCREASING','','','','','','','',...pair],['PROBE','','probe_01','DECREASING','','','','','','','',...pair]];
  download('仿真回放填写模板.csv','\ufeff'+CSV_COLUMNS.join(',')+'\n'+rows.map(r=>r.map(csvCell).join(',')).join('\n')+'\n','text/csv;charset=utf-8');
});
$('downloadReplayExample').addEventListener('click',async()=>{
  const button=$('downloadReplayExample');button.disabled=true;
  try{const data=await api('evidence-example',{schema:'AAS-WORKBENCH-SYNTHETIC-CSV-REQUEST/1'});
      if(data.data_mode!=='SYNTHETIC_DEMO'||typeof data.csv_text!=='string')throw Error('合成示例回执无效');
      download('synthetic-replay-not-measured.csv',data.csv_text,'text/csv;charset=utf-8');
  }catch(e){status('replayStatus',e.message,true);}finally{button.disabled=false;}
});
$('replayDemo').addEventListener('click',()=>{
  clearPreview();replayMode='SYNTHETIC_DEMO';replayText='';$('replayFile').value='';$('replayAuthorized').checked=false;
  $('replaySource').textContent='合成示例（非实测，仅验证工作流程）；不会用于真实设备故障结论。';replayButtons();
});
$('replayFile').addEventListener('change',async()=>{
  clearPreview();replayMode=null;replayText='';$('replayAuthorized').checked=false;replayButtons();
  const q=replayEpoch,file=$('replayFile').files[0];if(!file)return;
  try{if(file.size===0||file.size>1500000)throw Error('CSV 必须非空且不超过 1.5 MB');
      const bytes=await file.arrayBuffer();const content=new TextDecoder('utf-8',{fatal:true}).decode(bytes);
      if(q!==replayEpoch)return;replayText=content;replayMode='USER_DECLARED_SIMULATION';$('replaySource').textContent='用户声明的离线仿真：'+file.name+'。来源未经独立核实。';
  }catch(e){if(q===replayEpoch){$('replaySource').textContent='未能读取 UTF-8 CSV';status('replayStatus',e.message,true);}}
  finally{replayButtons();}
});
['replayDelay','replayBudget','replayAuthorized'].forEach(id=>$(id).addEventListener('input',clearPreview));
$('replayConfirm').addEventListener('change',()=>{replayEpoch++;evidenceResult=null;$('evidenceResult').hidden=true;replayButtons();});
function cell(tr,value){text(tr,'td',String(value));}
function renderPreview(v){
  $('replayReview').hidden=false;$('replayRunControls').hidden=false;
  $('replaySummary').textContent='训练 '+v.counts.TRAIN+' 组 · 验证 '+v.counts.VALIDATION+' 组 · 校准 '+v.counts.CALIBRATION+' 组 · 前瞻候选 '+v.counts.PROBE+' 组；采样间隔 '+num(v.sampling_interval_s)+' 秒；预算 '+num(v.remaining_budget)+'，可负担候选 '+v.budget_eligible_probes+' 项。预检不拟合模型。';
  $('replayScenes').replaceChildren();for(const s of v.scenes){const tr=document.createElement('tr');cell(tr,ROLE[s.role]+' / '+s.id);cell(tr,s.direction==='INCREASING'?'升程':'降程');cell(tr,s.samples);cell(tr,num(s.input_min)+' ～ '+num(s.input_max));cell(tr,s.output_min===null?'未观测':num(s.output_min)+' ～ '+num(s.output_max));cell(tr,num(s.cost));$('replayScenes').append(tr);}
  $('runtimeStatus').textContent=v.runtime_files_available?'已找到校验过的数值组件文件；实际运行仍需验证 Python 与依赖。':'缺少离线 DOR/ISGN 组件或 Python 3.11；可保留审核计划，暂不能计算。请联系管理员安装数值组件。';
}
$('replayPreview').addEventListener('click',async()=>{
  if($('replayPreview').disabled)return;clearPreview();const q=replayEpoch;
  if($('replayBudget').value===''||!$('replayBudget').checkValidity()){status('replayStatus','请输入有效的非负预算',true);return;}
  const req={schema:'AAS-WORKBENCH-EVIDENCE-REQUEST/1',review_request:reviewRequest,reviewed_plan_sha256:review.binding_sha256,data_mode:replayMode,csv_text:replayText,max_delay_samples:Number($('replayDelay').value),remaining_budget:Number($('replayBudget').value),data_authorized:true};
  replayBusy=true;replayButtons();status('replayStatus','正在检查回放结构、场景隔离与预算…');
  try{const v=await api('evidence-preview',req);if(q!==replayEpoch)return;replayRequest=req;replayPreview=v;renderPreview(v);status('replayStatus','预检通过；未拟合、未调用模型或 DOR。');}
  catch(e){if(q===replayEpoch)status('replayStatus',e.message,true);}
  finally{replayBusy=false;replayButtons();}
});
function renderEvidence(out){
  const r=out.numerical_result;const a=r.family_analysis;$('evidenceResult').hidden=false;$('evidenceSummary').replaceChildren();$('evidenceRows').replaceChildren();$('evidenceFrontier').replaceChildren();
  p($('evidenceSummary'),out.preview.data_mode==='SYNTHETIC_DEMO'?'合成示例结果（非实测）。':'用户声明的离线仿真回放（来源未经独立核实）。','dd-note');
  for(const [family,state] of Object.entries(r.portfolio_receipt.adapter_statuses)){p($('evidenceSummary'),(FAMILY[family]||family)+'：'+(state.status==='READY'?'数值粒子库已建立（不代表机理成立）；验证：'+(VALIDATION_LABEL[state.validation_status]||state.validation_status||'待审核'):'未通过求解合同：'+(state.reason||'请补充数据')));}
  const cross=r.portfolio_receipt.cross_family_validation;
  if(cross)p($('evidenceSummary'),'跨机理验证：'+(CROSS_LABEL[cross.selection_status]||cross.selection_status||'待审核'));
  if(r.active_discovery?.advisory?.identifiability_status==='HYPOTHESIS_CLASS_INADEQUATE')p($('evidenceSummary'),'重要限制：候选机理空间尚不完整，数值排序不能作为确定故障根因的依据。','dd-note');
  if(!a){p($('evidenceSummary'),'无法联合比较两种机理，未生成下一观测建议。');$('evidenceRank').hidden=true;return;}
  $('evidenceRank').hidden=false;
  const best=a.best_utility_per_cost_experiment_id;
  text($('evidenceSummary'),'strong',best?'类别辨识优先建议：'+best:'预算内没有正类别信息增益候选');
  p($('evidenceSummary'),'模型结构级建议：'+(r.recommendation?.experiment_id||'无')+'。二者目标不同，不应混同为故障根因。');
  if(a.ranked_experiments.length>1){const delta=a.ranked_experiments[0].utility_per_cost-a.ranked_experiments[1].utility_per_cost;p($('evidenceSummary'),'类别排序前两项的单位成本收益差：'+num(delta)+' bit / 成本单位；仅按本次计算排序，未验证排名稳健性。','dd-note');}
  p($('evidenceSummary'),'当前仅计算前瞻期望收益：类别先验熵 '+num(a.prior_family_entropy_bits)+' bit；排除 '+r.calibration_replays_excluded+' 组校准观测，未向 DOR 输入已获取观测。','dd-note');
  p($('evidenceSummary'),'未验证真实机理或完整假设空间；类别按数值适配器分组，包含饱和适配器内的线性参考。','dd-note');
  const structures=new Map((r.active_discovery.ranked_experiments||[]).map(s=>[s.experiment_id,s]));
  for(const x of a.ranked_experiments){const tr=document.createElement('tr');cell(tr,x.experiment_id);cell(tr,num(x.cost));cell(tr,num(x.expected_family_information_gain_bits));cell(tr,num(x.utility_per_cost));cell(tr,num(structures.get(x.experiment_id)?.expected_structure_information_gain_bits));$('evidenceRows').append(tr);}
  text($('evidenceFrontier'),'strong','单步预算与期望类别辨识收益');
  for(const x of a.one_step_budget_frontier)p($('evidenceFrontier'),'预算 '+num(x.budget)+'：'+(x.best_experiment_id||'无有效候选')+'；'+num(x.best_expected_family_information_gain_bits)+' bit','dd-note');
  p($('evidenceFrontier'),'这是单次下一观测的预算曲线，不是多轮实际诊断成功率。','dd-note');
}
$('replayRun').addEventListener('click',async()=>{
  if($('replayRun').disabled)return;const q=replayEpoch;replayBusy=true;evidenceResult=null;$('evidenceResult').hidden=true;replayButtons();
  status('replayStatus','正在本机拟合已审核的候选，并进行 DOR/ISGN 离线规划…');
  try{const out=await api('evidence-run',{...replayRequest,reviewed_preview_sha256:replayPreview.binding_sha256,operator_review_confirmed:true});
      if(q!==replayEpoch||!$('replayConfirm').checked)return;evidenceResult=out;renderEvidence(out);
      status('replayStatus','已计算下一项观测建议，请查看候选观测与成本。',false,'DOR 调用 '+out.provider_calls+' 次，模型 Token 0，未执行实验。');
  }catch(e){if(q===replayEpoch)status('replayStatus',e.message,true);}
  finally{replayBusy=false;replayButtons();}
});
$('downloadEvidence').addEventListener('click',()=>{if(evidenceResult)download('mechanism-evidence-plan.json',JSON.stringify(evidenceResult,null,2),'application/json');});


const DESIGN_NAMES={input_channel:'输入参量',response_channel:'响应参量',command_channel:'指令参量',measurement_channel:'测量参量',shared_timebase:'统一时间基准',uniform_sampling_interval:'均匀采样间隔',sweep_direction:'升降程方向',lower_and_upper_plateau_records:'上下平台观测记录',declared_linear_range:'明确线性工作区间',normal_training_records:'正常训练记录',up_sweep:'升程记录',down_sweep:'降程记录',context_stratification:'分工况组织',within_context_normal_replay:'分工况正常回放'};
function designName(k){return DESIGN_NAMES[k]||CHECK[k]||k;}
function algorithmButtons(){$('algorithmCompile').disabled=algorithmBusy||!reviewRequest||!review?.competition_handoff||!$('algorithmConfirm').checked;projectButtons();}
function resetAlgorithm(){algorithmEpoch++;algorithmResult=null;$('algorithmPanel').hidden=true;$('algorithmControls').hidden=true;$('algorithmResult').hidden=true;$('algorithmConfirm').checked=false;status('algorithmStatus','');algorithmButtons();}
function openAlgorithm(r){resetAlgorithm();$('algorithmPanel').hidden=false;const ready=!!r.competition_handoff;$('algorithmControls').hidden=!ready;
  $('algorithmScope').textContent=ready?'汇总已审核机理需要的特征和数据。':'这组机理暂不能自动生成特征清单，仍可查看和保存审核计划。';}
$('algorithmConfirm').addEventListener('change',()=>{algorithmEpoch++;algorithmResult=null;$('algorithmResult').hidden=true;status('algorithmStatus','');algorithmButtons();});
function renderAlgorithm(out){const m=out.manifest;$('algorithmResult').hidden=false;$('algorithmSummary').textContent='已保留 '+m.competition_candidate_ids.length+' 个候选；'+m.per_candidate_requirement_count+' 项原始需求，合并为 '+m.unique_requirement_count+' 项。训练仅可使用独立确认的训练数据。';
  $('algorithmCandidates').replaceChildren();for(const h of m.candidate_hints){const el=document.createElement('div');el.className='mw-group';text(el,'strong',h.hypothesis_id+' · '+(FAMILY[h.family]||h.family));
    p(el,'待设计特征：'+designName(h.feature_code)+'；当前仅规划，尚未实现检测特征。','dd-note');
    p(el,'所需数据：'+h.data_requirements.map(designName).join('；'));$('algorithmCandidates').append(el);}
  $('algorithmRequirements').replaceChildren();for(const r of m.competition_requirements){const tr=document.createElement('tr');cell(tr,r.kind==='feature_requirements'?'特征':'数据');cell(tr,designName(r.code));cell(tr,r.candidate_ids.join('、'));$('algorithmRequirements').append(tr);}}
$('algorithmCompile').addEventListener('click',async()=>{
  if($('algorithmCompile').disabled)return;const q=algorithmEpoch;algorithmBusy=true;algorithmResult=null;$('algorithmResult').hidden=true;algorithmButtons();
  status('algorithmStatus','正在核对审核包并调用本机 autogen…');
  try{const out=await api('algorithm-design',{schema:'AAS-WORKBENCH-DESIGN-REQUEST/1',review_request:reviewRequest,
          reviewed_plan_sha256:review.binding_sha256,operator_design_confirmed:true});
    if(q!==algorithmEpoch||!$('algorithmConfirm').checked)return;algorithmResult=out;renderAlgorithm(out);
    status('algorithmStatus','已生成检测所需的特征和数据清单。',false,'autogen 调用 '+out.provider_calls+' 次，模型 Token 0，未训练或执行算法。');
  }catch(e){if(q===algorithmEpoch)status('algorithmStatus',e.message,true);}finally{algorithmBusy=false;algorithmButtons();}
});
$('downloadAlgorithm').addEventListener('click',()=>{if(algorithmResult)download('mechanism-algorithm-design.json',JSON.stringify(algorithmResult,null,2),'application/json');});
$('openBaseline').addEventListener('click',async()=>{
  if(!algorithmResult||projectBusy)return;
  const record=await saveCurrentProject();
  if(!record){
    status('algorithmStatus',$('projectStatus').textContent,true);
    return;
  }
  if(record.design?.binding_sha256!==algorithmResult.binding_sha256){
    status('algorithmStatus','本次设计与已保存的版本不同。请重新打开项目并核对后继续。',true);
    return;
  }
  window.top.location.href='index.html#diagnostic-design?source='+record.project_id+'&revision='+record.revision;
});
document.addEventListener('click',async event=>{
  if(!event.target.closest('[data-save-independent]')||projectBusy)return;
  if(await saveCurrentProject())window.top.location.href='index.html#diagnostic-design';
  else $('projectStatus').scrollIntoView({block:'center'});
});

function snapshotSignature(){
  return JSON.stringify([currentInput(),review?.binding_sha256||null,
    evidenceResult?.binding_sha256||null,algorithmResult?.binding_sha256||null]);
}
function stageText(stage){return STAGE[stage]||stage;}
function shortId(id){return id.slice(-8);}
function projectButtons(){
  const changed=savedSignature!==snapshotSignature();
  const locked=projectBusy||busy||algorithmBusy||replayBusy;
  const hasDraft=!!($('equipment').value.trim()||$('goal').value.trim()||$('documentText').value.trim());
  $('saveProject').disabled=locked||!hasDraft||!changed;
  $('newProject').disabled=locked;
  $('example').disabled=locked;
  $('runMechanismExample').disabled=locked;
  $('openProject').disabled=locked||!$('projectList').value;
  $('projectList').disabled=projectBusy;
  $('refreshProjects').disabled=projectBusy;
  $('exportProject').disabled=locked||!savedProject;
  const identity=savedProject
    ? (savedProject.equipment||'未命名设备')+' · '+shortId(savedProject.project_id)+' · 版本 '+savedProject.revision+' · '+stageText(savedProject.stage)
    : '当前为新项目';
  const nextStage=algorithmResult?'算法设计需求':evidenceResult?'证据规划结果':review?'机理审核计划':'资料草稿';
  const removed=[];
  if(savedProject?.review&&!review)removed.push('机理审核');
  if(savedProject?.evidence&&!evidenceResult)removed.push('数值回执');
  if(savedProject?.design&&!algorithmResult)removed.push('算法设计需求');
  if(savedProject?.detection_report&&savedProject.detection_report.design_binding_sha256!==algorithmResult?.binding_sha256)
    removed.push('检测报告关联');
  $('projectIdentity').textContent=identity+(changed?'。有未保存的更改，本次可保存'+nextStage+'。':'。')
    +(removed.length?'保存后将从当前版本移除已失效的'+removed.join('、')+'。':'');
  if(algorithmResult){
    $('openBaseline').disabled=locked;
    $('handoffProjectNote').textContent='进入检测时会保存当前进度。完成比较后，可将报告存回此项目。';
  }
  const report=savedProject?.detection_report;
  $('projectDetection').hidden=!report||report.design_binding_sha256!==algorithmResult?.binding_sha256;
}
function formatUpdated(value){
  if(!value)return '';
  const date=new Date(typeof value==='number'&&value<1e12?value*1000:value);
  return Number.isNaN(date.getTime())?String(value):date.toLocaleString('zh-CN',{hour12:false});
}
function projectOption(row){
  const label=[shortId(row.project_id),row.equipment||'未命名设备','版本 '+row.revision,stageText(row.stage),formatUpdated(row.updated_at),row.goal];
  return [row.project_id,label.filter(Boolean).join(' · ')];
}
async function refreshProjects(){
  const n=++projectListRequest;
  const previous=$('projectList').value;
  try{
    const data=await api('projects');
    if(n!==projectListRequest)return;
    options($('projectList'),data.projects.map(projectOption),data.projects.length?'请选择要打开的项目':'暂无已保存项目');
    const selected=savedProject?.project_id||pendingProjectId||previous;
    if(data.projects.some(row=>row.project_id===selected))$('projectList').value=selected;
  }catch(err){
    if(n===projectListRequest)status('projectStatus','项目列表读取失败：'+err.message,true);
  }finally{projectButtons();}
}
function setProjectBusy(value){
  projectBusy=value;
  $('projectWorkspace').inert=value;
  $('projectWorkspace').setAttribute('aria-busy',String(value));
  projectButtons();
}
function showSavedProject(record){
  savedProject=record;pendingProjectId=null;
  const address=new URL(location.href);
  if(record)address.searchParams.set('project',record.project_id);
  else address.searchParams.delete('project');
  window.history.replaceState(null,'',address);
  if(window.parent!==window)window.parent.aasReplaceWorkspaceRoute?.('mechanism-workbench'+address.search);
  const revisions=record?.history||[];
  $('projectHistory').hidden=!revisions.length;
  $('projectVersions').replaceChildren();
  for(const row of [...revisions].reverse())
    text($('projectVersions'),'li','版本 '+row.revision+' · '+stageText(row.stage)+' · '+formatUpdated(row.updated_at));
  const panel=$('projectDetection'),report=record?.detection_report;
  panel.replaceChildren();
  if(report){
    text(panel,'strong','已关联的异常检测报告');
    const outcome=report.status==='DEV_EVIDENCE_INSUFFICIENT'?'开发验证证据不足':'已完成开发验证比较';
    p(panel,outcome+' · '+(report.filename||'')+' · 比较 '+report.candidate_comparison.length+' 个基线算法。');
    const link=text(panel,'a','打开检测报告');
    link.className='dd-link';link.target='_blank';link.rel='noopener';
    link.href='diagnostic-design.html?project='+encodeURIComponent(report.detection_project_id);
  }
  savedSignature=snapshotSignature();
  projectButtons();
}
function fillProjectInput(input){
  const meta=input?.metadata||{};
  $('equipment').value=meta.equipment||'';$('goal').value=meta.goal||'';
  $('documentText').value=input?.document||'';
  $('timeColumn').value=meta.time_column||'';$('contextColumn').value=meta.context_column||'';
  $('labelColumn').value=meta.label_column||'';
  $('authorized').checked=input?.authorized===true;$('observable').checked=meta.observable_confirmed===true;
  $('channels').replaceChildren();
  for(const row of meta.observations||[])channel(row.name,row.unit);
  while($('channels').children.length<2)channel();
}
function restoreProject(record){
  status('mechanismCaseStatus','');
  invalidate();
  fillProjectInput(record.draft_input);
  exampleDeclarations=mechanismExample.matches(record.draft_input);
  const rr=record.review_request,r=record.review;
  if(rr&&r){
    request=record.draft_input;
    // The reviewed receipt already contains every extracted group and both source bindings.
    draft={status:'READY_FOR_OPERATOR_REVIEW',groups:[r.group,...r.other_groups].sort((a,b)=>Number(a.id.slice(1))-Number(b.id.slice(1))),
      source:r.source,input_sha256:r.binding.input_sha256,source_receipt_sha256:r.binding.source_receipt_sha256};
    renderDraft(draft,rr.group_id);
    $('action').value=rr.action;$('focusWrap').hidden=rr.action!=='FOCUS';
    $('focus').value=rr.focus_candidate_id||'';$('confirm').checked=true;
    reviewRequest=rr;review=r;
    renderPlan(r);openEvidence(r);openAlgorithm(r);
    status('inputStatus','已恢复项目保存的原文与候选依据。');
    status('planStatus','已恢复本次人工审核的计划。');
  }
  if(record.evidence){
    evidenceResult=record.evidence;
    const preview=evidenceResult.preview;
    $('replayDelay').value=String(preview.max_delay_samples);
    $('replayBudget').value=String(preview.remaining_budget);
    renderPreview(preview);renderEvidence(evidenceResult);
    $('replayRunControls').hidden=true;
    $('runtimeStatus').textContent='已恢复该版本的回放预检记录；重新计算前请再次选择并核对回放。';
    status('replayStatus','已恢复保存的数值规划回执。');
  }
  if(record.design){
    algorithmResult=record.design;renderAlgorithm(algorithmResult);
    status('algorithmStatus','已恢复保存的算法设计需求。');
  }
  showSavedProject(record);buttons();replayButtons();algorithmButtons();syncTabs();
  $('projectTools').open=false;
  tabs.select(record.design?'design':record.evidence?'evidence':record.review?'plan':'source');
}
function canDiscardChanges(){
  return savedSignature===snapshotSignature()||window.confirm('当前项目有未保存的更改。放弃这些更改并继续？');
}
// A workspace switch replaces the iframe. Ask before losing a draft on that
// route as well as on a browser refresh or a link to a separate page.
let leavingConfirmed=false;
window.aasAllowProjectNavigation=()=>{
  if(!canDiscardChanges())return false;
  leavingConfirmed=true;
  return true;
};
window.addEventListener('beforeunload',event=>{
  if(!leavingConfirmed&&savedSignature!==snapshotSignature()){
    event.preventDefault();
    event.returnValue='';
  }
});
window.addEventListener('pageshow',()=>{leavingConfirmed=false;});
async function openProject(id){
  if(!id||projectBusy||!canDiscardChanges())return;
  setProjectBusy(true);status('projectStatus','正在读取已保存版本…');
  try{
    const record=await api('project?id='+encodeURIComponent(id));
    restoreProject(record);
    $('projectList').value=record.project_id;
    status('projectStatus','已打开项目，版本 '+record.revision+'。');
  }catch(err){status('projectStatus','打开项目失败：'+err.message,true);}
  finally{setProjectBusy(false);}
}
function startBlankProject(){
  exampleDeclarations=false;
  status('mechanismCaseStatus','');
  invalidate();fillProjectInput(null);showSavedProject(null);
  tabs.select('source');
  $('projectList').value='';projectButtons();status('projectStatus','已新建空白项目。');
}
$('newProject').addEventListener('click',()=>{
  if(!canDiscardChanges())return;
  startBlankProject();
  $('projectTools').open=false;
  $('equipment').focus();
});
$('projectList').addEventListener('change',projectButtons);
$('openProject').addEventListener('click',() => openProject($('projectList').value));
$('refreshProjects').addEventListener('click',() => refreshProjects());
async function saveCurrentProject(){
  if(projectBusy||busy||algorithmBusy||replayBusy)return null;
  if(savedProject&&savedSignature===snapshotSignature())return savedProject;
  if($('saveProject').disabled)return null;
  const input=reviewRequest?request:currentInput();
  if(input.document.trim()&&!input.authorized){
    status('projectStatus','保存资料原文前，请先勾选“我有权使用所提供的设备资料”。',true);
    $('authorized').focus();return;
  }
  setProjectBusy(true);status('projectStatus','正在保存当前项目…');
  try{
    if(!savedProject&&!pendingProjectId){
      const bytes=crypto.getRandomValues(new Uint8Array(16));
      pendingProjectId=Array.from(bytes,b=>b.toString(16).padStart(2,'0')).join('');
    }
    const record=await api('project-save',{
      schema:'AAS-WORKBENCH-PROJECT-SAVE/1',
      project_id:savedProject?.project_id||pendingProjectId,expected_revision:savedProject?.revision||0,
      draft_input:input,review_request:reviewRequest,reviewed_plan_sha256:review?.binding_sha256||null,
      evidence_binding_sha256:evidenceResult?.binding_sha256||null,design_binding_sha256:algorithmResult?.binding_sha256||null
    });
    showSavedProject(record);status('projectStatus','已保存项目，版本 '+record.revision+'。');
    await refreshProjects();
    return record;
  }catch(err){
    if(err.status===409)await refreshProjects();
    const message=err.status===409?'项目已有更新，本页编辑内容仍然保留。可从列表中重新打开最新版本。':err.message;
    status('projectStatus','保存失败：'+message,true);
  }finally{setProjectBusy(false);}
  return null;
}
$('saveProject').addEventListener('click',saveCurrentProject);
$('exportProject').addEventListener('click',async()=>{
  if(!savedProject||projectBusy)return;
  setProjectBusy(true);
  try{
    const response=await apiResponse('project-export?id='+encodeURIComponent(savedProject.project_id));
    const blob=await response.blob();
    // Keep the server's exact receipt bytes, including numeric representations used in hashes.
    const disposition=response.headers.get('Content-Disposition')||'';
    const match=/filename="(aas-project-[a-f0-9]+-r(\d+)\.json)"/.exec(disposition);
    download(match?match[1]:'aas-project-'+savedProject.project_id+'.json',blob,'application/json');
    status('projectStatus',(match?'已导出本机保存的版本 '+match[2]:'已导出本机保存的项目')+'。'+(savedSignature!==snapshotSignature()?'当前未保存的更改未包含在导出文件中。':''));
  }catch(err){status('projectStatus','导出失败：'+err.message,true);}
  finally{setProjectBusy(false);}
});
async function initializeProjects(){
  let returnId=new URLSearchParams(location.search).get('project');
  try{
    const key='aas.mechanism.project.open.v1',raw=sessionStorage.getItem(key);
    if(raw){sessionStorage.removeItem(key);const item=JSON.parse(raw);if(!returnId&&typeof item?.id==='string')returnId=item.id;}
  }catch(_){/* The project picker also works when session storage is unavailable. */}
  await refreshProjects();
  if(returnId)await openProject(returnId);
}

channel();channel();
savedSignature=snapshotSignature();
projectButtons();
initializeProjects();
})();
