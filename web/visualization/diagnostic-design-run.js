(function(){
'use strict';
const $=id=>document.getElementById(id);
const labels={max_zscore:'统计偏差检测',pca_residual:'PCA 残差检测',isolation_forest:'Isolation Forest',mechanism_residual:'机理关系残差',portfolio:'DOR 综合判定'};
let project=null,task=null,report=null,timer=null,epoch=0,busy=false,configured=false;
let binding=null,returnToProject=null;
const workbench='/api/v2/diagnostic-design/mechanism-workbench/';
function text(id,s,error=false){const n=$(id);n.textContent=s;n.classList.toggle('dd-error',error);}
async function api(path,opts={}){
  const r=await fetch(path,{credentials:'same-origin',cache:'no-store',...opts});
  if(r.status===401){window.top.location.href='/';throw new Error('会话已过期');}
  const d=await r.json();if(!r.ok)throw new Error(d.error||'请求失败');return d;
}
const post=(path,body)=>api(path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
function endTimer(){if(timer){clearTimeout(timer);timer=null;}}
function close(){if(window.AASFrozenRun)window.AASFrozenRun.close();epoch++;endTimer();binding=returnToProject=null;$('projectDetectionPanel').hidden=true;$('attachProjectDetection').disabled=true;project=task=report=null;busy=false;configured=false;$('designRunPanel').hidden=true;$('designReport').hidden=true;}
function cell(tr,t){const td=document.createElement('td');td.textContent=String(t??'—');tr.append(td);}
function rate(n){return n===null||n===undefined?'不可评价':(100*n).toFixed(1)+'%';}
function errorMetric(metrics, kind){
  const normal = kind === 'false_alarms';
  const group = normal ? '正常' : '异常';
  const known = metrics[normal ? 'known_normal' : 'known_abnormal'];
  const correct = metrics[normal ? 'true_normal' : 'true_abnormal'];
  const unresolved = metrics[normal ? 'unresolved_normal' : 'unresolved_abnormal'];
  const errors = metrics[kind];
  const fraction = metrics[normal ? 'false_alarm_rate_supported' : 'miss_rate_supported'];
  if(known === 0)return '无已知'+group+'样本';
  let judged = null;
  if(correct != null && errors != null)judged = correct + errors;
  else if(known != null && unresolved != null)judged = known - unresolved;
  if(judged === 0 && known > 0)return '已知'+group+'样本均未判定';
  if(errors == null || judged === 0)return '报告未记录足够的'+group+'样本统计';
  const total = judged == null ? errors+' 行' : errors+' / '+judged;
  return fraction == null ? total : total+' · '+rate(fraction);
}
function row(name,m,fit,score,contexts){
  const tr=document.createElement('tr');
  cell(tr,name);cell(tr,rate(m.coverage)+' ('+m.supported+'/'+m.rows+')');
  cell(tr,errorMetric(m,'false_alarms'));
  cell(tr,errorMetric(m,'misses'));
  cell(tr,m.unresolved+'（'+m.unresolved_abnormal+'）');
  cell(tr,fit==null?'—':fit.toFixed(3)+' / '+score.toFixed(3));cell(tr,contexts);$('designMetrics').append(tr);
}
function draw(){
  if(!report)return;
  const candidate=report.validation_results.find(x=>x.candidate===$('designTraceChoice').value);
  if(!candidate)return;
  const svg=$('designTrace');svg.replaceChildren();const ns='http://www.w3.org/2000/svg';
  function el(tag,attrs,value){const x=document.createElementNS(ns,tag);Object.entries(attrs).forEach(([k,v])=>x.setAttribute(k,v));if(value!==undefined)x.textContent=value;svg.append(x);return x;}
  const x0=48,x1=780,y0=12,y1=150;
  [0,.1,.5,1].forEach(v=>{const y=y1-v*(y1-y0);el('line',{x1:x0,x2:x1,y1:y,y2:y,stroke:v===.1?'#c85b4d':'currentColor','stroke-opacity':v===.1?'.9':'.16','stroke-dasharray':v===.1?'5 4':'none'});el('text',{x:8,y:y+4,fill:'currentColor','font-size':11},String(v));});
  const rows=candidate.validation;let d='',active=false;
  rows.forEach((r,i)=>{const x=x0+(x1-x0)*i/Math.max(1,rows.length-1);if(r.p===null){active=false;return;}const y=y1-r.p*(y1-y0);d+=(active?'L':'M')+x.toFixed(2)+' '+y.toFixed(2)+' ';active=true;});
  if(d)el('path',{d,fill:'none',stroke:'var(--brand)','stroke-width':'1.6','stroke-linejoin':'round'});
  else el('text',{x:400,y:83,fill:'currentColor','text-anchor':'middle','font-size':14},'无支持的校准参考');
  el('text',{x:x0,y:176,fill:'currentColor','font-size':11},'开发验证起点');el('text',{x:x1,y:176,fill:'currentColor','font-size':11,'text-anchor':'end'},'开发验证终点');
  const ix=report.validation_index;
  text('designTraceInfo','时间：'+ix[0].time+' ～ '+ix[ix.length-1].time+'；可用参考 '+rows.filter(x=>x.p!==null).length+'/'+rows.length+' 行。');
}
async function showAttachment(e){
  if(!binding)return;
  $('projectDetectionPanel').hidden=false;
  $('attachProjectDetection').disabled=true;
  text('projectDetectionTitle','关联机理分析项目');
  text('projectDetectionStatus','正在核对冻结方案的来源项目…');
  try{
    const target=await api(workbench+'project?id='+encodeURIComponent(binding.project_id));
    if(e!==epoch)return;
    text('projectDetectionTitle',target.equipment+' · 机理分析项目');
    if(target.detection_report?.detection_project_id===project){
      if(target.revision===binding.revision+1&&target.detection_report.source_revision===binding.revision){
        document.dispatchEvent(new CustomEvent('aas-project-report-saved',{detail:target}));
      }
      text('projectDetectionStatus','此开发验证比较已保存到项目。');
    }else if(target.revision!==binding.revision||target.design?.binding_sha256!==binding.design_binding_sha256){
      text('projectDetectionStatus','来源项目已更新。请返回项目，按最新版本重新准备检测方案。',true);
    }else{
      text('projectDetectionStatus','将把本次开发验证指标保存到项目版本 '+target.revision+'。此比较使用已审核参量的数据驱动基线。');
      $('attachProjectDetection').disabled=false;
    }
  }catch(err){if(e===epoch)text('projectDetectionStatus',err.message,true);}
}
$('attachProjectDetection').addEventListener('click',async()=>{
  const button=$('attachProjectDetection');
  if(button.disabled||!binding||!report||report.project_id!==project)return;
  const e=epoch;button.disabled=true;
  try{
    const saved=await post(workbench+'project-detection',{
      project_id:binding.project_id,expected_revision:binding.revision,
      design_binding_sha256:binding.design_binding_sha256,detection_project_id:project
    });
    if(e!==epoch)return;
    document.dispatchEvent(new CustomEvent('aas-project-report-saved',{detail:saved}));
    text('projectDetectionStatus','开发验证比较已保存到「'+saved.equipment+'」，当前版本 '+saved.revision+'。');
  }catch(err){
    if(e===epoch){await showAttachment(e);if(e===epoch&& !button.disabled)text('projectDetectionStatus',err.message,true);}
  }
});
$('returnToReportProject').addEventListener('click',()=>{
  if(binding&&returnToProject)returnToProject(binding.project_id);
});
function display(r){
  report=r;showAttachment(epoch);$('designReport').hidden=false;$('designMetrics').replaceChildren();
  const rec=r.recommendation;
  text('designRecommendation',!rec?'历史报告：未启用推荐规则。':(rec.candidate?'推荐进入独立留出检验：'+(labels[rec.candidate]||rec.candidate)+'。':'暂不推荐唯一方案。')+rec.reason);
  const mech=r.source_receipt.relation;
  const lines=[];
  if(mech){
    lines.push('确认关系：'+mech.response+' ← '+mech.driver+'（'+(mech.kind==='tracking_difference'?'同单位跟踪误差':'训练拟合响应参考')+'）');
    const info=r.source_receipt.candidates.find(x=>x.candidate==='mechanism_residual');
    if(info){info.fitted_contexts.forEach(x=>{const p=x.parameters;lines.push((r.context_names[x.context]||'已覆盖工况')+'：训练 '+x.n_train+' 行，参考系数 '+p.slope.toPrecision(5)+'，截距 '+p.intercept.toPrecision(5)+(p.r2===null?'':'，训练拟合 R² '+p.r2.toFixed(3)));});
      const reasons={TRAIN_LT_20:'正常训练行不足',AFFINE_SOURCE_EXCITATION_INSUFFICIENT:'输入或响应激励不足',AFFINE_SOURCE_R2_LT_0_5:'正常训练拟合关系过弱',RESIDUAL_SOURCE_INVALID:'残差计算无效'};
      info.skipped_contexts.forEach(x=>lines.push((r.context_names[x.context]||'工况')+'：未拟合（'+(reasons[x.reason]||'证据不足')+'）'));
    }
  }else lines.push('未确认结构化关系，执行纯数据驱动候选。');
  const receipt=$('mechanismReceipt');receipt.replaceChildren();lines.forEach(s=>{const p=document.createElement('p');p.textContent=s;receipt.append(p);});
  r.candidate_comparison.forEach(x=>row(labels[x.candidate]||x.candidate,x.metrics,x.fit_seconds,x.score_seconds,x.calibrated_context_count+' / '+x.fitted_context_count));
  row(labels.portfolio,r.portfolio_metrics,null,null,'需全部候选支持且一致');
  const sel=$('designTraceChoice');sel.replaceChildren();r.validation_results.forEach(x=>{const o=document.createElement('option');o.value=x.candidate;o.textContent=labels[x.candidate]||x.candidate;sel.append(o);});draw();
  $('designWarnings').replaceChildren();r.warnings.forEach(s=>{const p=document.createElement('p');p.className='dd-message';p.textContent=s;$('designWarnings').append(p);});
  text('designProvenance','实际运行：autogen '+r.providers.autogen.slice(0,8)+' · DOR/FEC '+r.providers.dor.slice(0,8)+'；训练 '+r.role_counts.train+' / 校准 '+r.role_counts.calibration+' / 开发验证 '+r.role_counts.validation+' 行；本次设计：最终留出未评分。'+(r.model_saved?'候选模型已保存。':'未保存可复用模型。'));if(window.AASFrozenRun)window.AASFrozenRun.open(project,r);
}
function updateButton(ready){$('designStart').disabled=busy||!configured||!ready;}
async function poll(e){
  if(e!==epoch||!task)return;
  try{
    const t=await api('/api/task-status?task_id='+encodeURIComponent(task));
    if(e!==epoch)return;
    text('designProgress',t.message+' · '+t.progress+'%');$('designCancel').hidden=!t.cancellable;
    if(['completed','failed','cancelled','interrupted'].includes(t.status)){busy=false;task=null;$('designCancel').hidden=true;await load(e);if(t.status!=='completed'&&e===epoch)text('designProgress',t.error||t.message||'任务未完成',t.status==='failed');}
    else timer=setTimeout(()=>poll(e),700);
  }catch(err){if(e===epoch){text('designProgress',err.message,true);timer=setTimeout(()=>poll(e),2000);}}
}
async function load(e){
  const r=await api('/api/v2/diagnostic-design/run?id='+encodeURIComponent(project));if(e!==epoch)return;
  if(r.status==='completed'){busy=false;task=null;updateButton(false);text('designProgress',r.report.status==='DEV_EVIDENCE_INSUFFICIENT'?'参考证据不足，保留未决；未取得部署资格。':'已完成开发验证；未取得部署资格。');display(r.report);return;}
  if(r.status==='running'){busy=true;task=r.task_id;updateButton(false);endTimer();poll(e);return;}
  busy=false;updateButton(true);text('designProgress',r.status==='NOT_STARTED'?'尚未开始比较检测算法。':'上次任务未完成，可重新执行。');
}
async function open(id,source=null,onReturn=null){
  close();project=id;binding=source;returnToProject=onReturn;const e=epoch;$('designRunPanel').hidden=false;$('designStart').disabled=true;$('designCancel').hidden=true;
  text('designRuntime','正在检查运行组件…');text('designProgress','');
  try{const r=await api('/api/v2/diagnostic-design/runtime');if(e!==epoch)return;configured=r.configured;text('designRuntime',r.message,!r.configured);await load(e);}
  catch(err){if(e===epoch)text('designProgress',err.message,true);}
}
async function start(id){
  if(id!==project||!project)return false;
  if(report||busy)return true;
  if(!configured||$('designStart').disabled)return false;
  const e=epoch;busy=true;updateButton(false);text('designProgress','正在提交冻结项目…');
  try{const r=await post('/api/v2/diagnostic-design/start',{id:project});if(e!==epoch)return false;task=r.task_id;poll(e);return true;}
  catch(err){if(e===epoch){busy=false;updateButton(true);text('designProgress',err.message,true);}return false;}
}
$('designStart').addEventListener('click',()=>start(project));
$('designCancel').addEventListener('click',async()=>{if(!task)return;try{await post('/api/task-cancel',{task_id:task,confirm:true});$('designCancel').hidden=true;}catch(e){text('designProgress',e.message,true);}});
$('designTraceChoice').addEventListener('change',draw);
window.AASDiagnosticRun={open,close,start,errorMetric};
})();
