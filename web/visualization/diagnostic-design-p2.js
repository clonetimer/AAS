(function(){
'use strict';
const $=id=>document.getElementById(id),base='/api/v2/diagnostic-design/';
const labels={max_zscore:'统计偏差检测',pca_residual:'PCA 残差检测',isolation_forest:'Isolation Forest',mechanism_residual:'机理关系残差'};
let project=null,dev=null,task=null,timer=null,epoch=0,busy=false,state=null,ready=false;
let replayRows=[],replayFilter='all';
function text(id,v,error=false){$(id).textContent=v;$(id).classList.toggle('dd-error',error);}
function end(){if(timer)clearTimeout(timer);timer=null;}
function showCancel(cancellable){
 $('frozenCancel').hidden=!cancellable || task?.type!=='final';
 $('replayCancel').hidden=!cancellable || task?.type!=='replay';
}
function close(){showCancel(false);epoch++;end();project=dev=task=state=null;busy=ready=false;$('frozenPanel').hidden=true;$('replayPanel').hidden=true;$('finalReport').hidden=true;$('replayReport').hidden=true;}
async function api(path,opts={}){
 const r=await fetch(path,{credentials:'same-origin',cache:'no-store',...opts});if(r.status===401){window.top.location.href='/';throw new Error('会话已过期');}
 const j=await r.json();if(!r.ok)throw new Error(j.error||'请求失败');return j;
}
const query=(path,id=project)=>base+path+'?id='+encodeURIComponent(id);
const post=(path,data)=>api(base+path,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)});
function label(n){return labels[n]||n;}
function pct(v){return v==null?'不可评价':(100*v).toFixed(1)+'%';}
function summary(r,supervised){
 const m=r.metrics;
 const rows='共 '+m.rows+' 行，已判定 '+m.supported+' 行（'+pct(m.coverage)+'），异常报警 '+m.alarm_rows+' 行，未决 '+m.unresolved+' 行。';
 let result;
 if(supervised){
  const metric=window.AASDiagnosticRun.errorMetric;
  result='按已判定且状态已知的行核对，误报：'+metric(m,'false_alarms')+'，漏报：'+metric(m,'misses')+'。';
  if(m.unresolved_abnormal>0)result+='另有 '+m.unresolved_abnormal+' 行已知异常未判定。';
 }else{
  result='回放仅统计报警和未判定行数。核对误报和漏报需要逐行确认实际状态。';
 }
 return label(r.candidate)+'。'+rows+result+'本次使用已保存的模型和校准参考。';
}
function controls(){
 const f=state&&state.final,locked=f&&f.status!=='NOT_STARTED';
 $('finalCandidate').disabled=busy||!!locked;
 $('finalConfirm').disabled=busy||!!(f&&['running','completed'].includes(f.status));
 $('finalStart').disabled=busy||!ready||!$('finalConfirm').checked||!$('finalCandidate').value||!!(f&&['running','completed'].includes(f.status));
 $('replayStart').disabled=busy||!ready||!(f&&f.status==='completed')||!$('replayConfirm').checked||!$('replayFile').files[0];
 $('replayFile').disabled=busy;$('replayConfirm').disabled=busy;
}
function renderReplayRows(){
 const filtered=replayFilter==='alarm'?replayRows.filter(x=>x.decision==='ABNORMAL'):replayFilter==='unresolved'?replayRows.filter(x=>x.decision==='UNRESOLVED'):replayRows.slice(0,30);
 $('replayRows').replaceChildren();
 filtered.forEach((x,i)=>{const tr=document.createElement('tr');tr.dataset.decision=x.decision;tr.dataset.time=String(x.time);[x.time,x.score==null?'—':x.score.toPrecision(5),x.p==null?'—':x.p.toFixed(5),{NORMAL:'正常',ABNORMAL:'异常',UNRESOLVED:'未决'}[x.decision]||x.decision].forEach(v=>{const td=document.createElement('td');td.textContent=v;tr.append(td);});$('replayRows').append(tr);});
 const counts={all:Math.min(30,replayRows.length),alarm:replayRows.filter(x=>x.decision==='ABNORMAL').length,unresolved:replayRows.filter(x=>x.decision==='UNRESOLVED').length};
 $('replayTableWrap').setAttribute('aria-label',replayFilter==='all'?'前30行回放结果':replayFilter==='alarm'?'全部报警行':'全部未决行');
 $('replayRowFilters').querySelectorAll('[data-replay-filter]').forEach(b=>b.setAttribute('aria-pressed',String(b.dataset.replayFilter===replayFilter)));
 const label=replayFilter==='all'?'显示前 '+counts.all+' 行':replayFilter==='alarm'?'显示全部 '+counts.alarm+' 行报警':'显示全部 '+counts.unresolved+' 行未决';
 text('replayFilterCount',label);
}
function showReplay(rec){
 if(rec.status!=='completed')return;
 const r=rec.report;$('replayReport').hidden=false;text('replaySummary',summary(r,false));
 $('exportReplay').href=query('export-replay')+'&replay_id='+encodeURIComponent(rec.id);
 replayRows=Array.isArray(r.rows)?r.rows:[];replayFilter='all';$('replayRowFilters').hidden=false;
 const first=replayRows.find(x=>x.decision==='ABNORMAL');
 text('replayFirstAlarm',first?'首个报警：'+first.time+' 秒；共 '+replayRows.filter(x=>x.decision==='ABNORMAL').length+' 行报警。点击“只看报警”查看全部报警时刻。':'本次没有报警。');
 renderReplayRows();
}
async function refresh(e){
 const r=await api(query('frozen-status'));if(e!==epoch)return;state=r;
 const f=r.final,locked=f.status!=='NOT_STARTED';
 if(locked){$('finalCandidate').value=f.candidate;text('finalSelectionNote','已锁定：'+label(f.candidate)+'。不得更换候选。');}
 else text('finalSelectionNote',dev.recommendation&&dev.recommendation.candidate?'默认采用开发验证推荐；确认后锁定。':'无唯一推荐；如需离线检验，由维护人员确认一个实验候选，非系统推荐。');
 const completed=f.status==='completed';$('finalReport').hidden=!completed;$('replayPanel').hidden=!completed;
 if(completed){text('finalSummary',summary(f.report,true));$('exportFrozenModel').href=query('export-model');}
 const list=$('replayList');list.replaceChildren();if(!r.replays.length)list.textContent='暂无回放记录。';
 for(const x of r.replays){
  const item=document.createElement('div');item.className='dd-project';const a=document.createElement('div');a.textContent=x.filename+' · '+({completed:'已完成',running:'运行中',failed:'失败',cancelled:'已取消',interrupted:'已中断'}[x.status]||x.status);
  item.append(a);if(x.status==='completed'){const b=document.createElement('button');b.textContent='查看回放';b.addEventListener('click',async()=>{try{const v=await api(query('replay-result')+'&replay_id='+encodeURIComponent(x.id));if(e===epoch)showReplay(v);}catch(err){if(e===epoch)text('replayProgress',err.message,true);}});item.append(b);}list.append(item);
 }
 const active=f.status==='running'?{...f,type:'final'}:r.replays.find(x=>x.status==='running');
 busy=!!active;task=active?{id:active.task_id,type:active.type==='final'?'final':'replay',replay_id:active.id}:null;
 showCancel(!!active);
 controls();if(active){end();poll(e);}
 else if(locked&&!completed)text('frozenProgress','上次留出任务未完成，只能重试已锁定候选。');
}
async function poll(e){
 if(e!==epoch||!task)return;
 const current=task;
 try{
  const r=await api('/api/task-status?task_id='+encodeURIComponent(current.id));if(e!==epoch)return;
  text(current.type==='final'?'frozenProgress':'replayProgress',r.message+' · '+r.progress+'%');
  showCancel(r.cancellable);
  if(['completed','failed','cancelled','interrupted'].includes(r.status)){
    task=null;busy=false;showCancel(false);await refresh(e);
    if(e!==epoch)return;
    if(r.status==='completed'){text(current.type==='final'?'frozenProgress':'replayProgress',current.type==='final'?'留出检验已完成。':'历史回放已完成。');
      if(current.type==='final' && window.AASDetectionTabs.current==='compare') window.AASDetectionTabs.select('replay',true);
      if(current.replay_id){const q=await api(query('replay-result')+'&replay_id='+encodeURIComponent(current.replay_id));if(e===epoch)showReplay(q);}
    }else text(current.type==='final'?'frozenProgress':'replayProgress',r.error||r.message,true);
  }else timer=setTimeout(()=>poll(e),700);
 }catch(err){if(e===epoch){text(current.type==='final'?'frozenProgress':'replayProgress',err.message,true);timer=setTimeout(()=>poll(e),1800);}}
}
async function open(id,r){
 close();project=id;dev=r;const e=epoch;$('frozenPanel').hidden=false;$('finalConfirm').checked=false;$('replayConfirm').checked=false;$('replayFile').value='';$('replaySheet').value='';$('replaySheetWrap').hidden=true;$('frozenControls').hidden=true;
 text('frozenProgress','');text('replayProgress','');
 const candidates=r.saved_candidates||[];
 if(!candidates.length){text('frozenAvailability','该报告未保存可复用模型（旧版本或校准证据不足），不会补造或重新训练原模型。');return;}
 text('frozenAvailability',candidates.length+' 个候选已保存拟合参数及校准参考，恢复评分与原模型一致。');
 $('frozenControls').hidden=false;$('finalCandidate').replaceChildren();
 for(const c of candidates){const o=document.createElement('option');o.value=c.candidate;o.textContent=label(c.candidate);$('finalCandidate').append(o);}
 const recommended=r.recommendation&&r.recommendation.candidate;
 if(candidates.some(x=>x.candidate===recommended))$('finalCandidate').value=recommended;else {$('finalCandidate').selectedIndex=-1;}
 try{
  const p=await api(query('project'));if(e!==epoch)return;
  const c=p.plan.config;text('replaySchema','必需列：'+[c.time_column,...c.observations.map(x=>x.name+'（'+x.unit+'）'),...(c.context_column?[c.context_column]:[])].join('、')+'。时间格式沿用原项目。');
  const a=await api(base+'runtime');if(e!==epoch)return;ready=a.configured;if(!ready)text('frozenAvailability',a.message,true);
  await refresh(e);
 }catch(err){if(e===epoch)text('frozenProgress',err.message,true);}
}
$('finalConfirm').addEventListener('change',controls);$('finalCandidate').addEventListener('change',()=>{$('finalConfirm').checked=false;controls();});
$('replayConfirm').addEventListener('change',controls);$('replayFile').addEventListener('change',()=>{$('replayConfirm').checked=false;$('replaySheetWrap').hidden=!$('replayFile').files[0]||!$('replayFile').files[0].name.toLowerCase().endsWith('.xlsx');controls();});
$('replayRowFilters').addEventListener('click',event=>{const button=event.target.closest('[data-replay-filter]');if(!button)return;replayFilter=button.dataset.replayFilter;renderReplayRows();});
$('jumpFirstAlarm').addEventListener('click',()=>{const row=[...$('replayRows').querySelectorAll('tr')].find(x=>x.dataset.decision==='ABNORMAL')||replayRows.find(x=>x.decision==='ABNORMAL');if(row instanceof HTMLElement){row.scrollIntoView({behavior:'smooth',block:'center'});row.focus?.();}else if(row){replayFilter='alarm';renderReplayRows();$('replayRows').querySelector('tr')?.scrollIntoView({behavior:'smooth',block:'center'});}});
$('finalStart').addEventListener('click',async()=>{
 if(busy||!ready||!$('finalConfirm').checked||!project)return;const e=epoch;busy=true;controls();text('frozenProgress','正在锁定候选…');
 try{const r=await post('final',{id:project,candidate:$('finalCandidate').value,confirm:true});if(e!==epoch)return;task={id:r.task_id,type:'final'};poll(e);}
 catch(err){if(e===epoch){busy=false;text('frozenProgress',err.message,true);await refresh(e).catch(()=>controls());}}
});
function enc(s){let b='';const a=new TextEncoder().encode(s);for(let i=0;i<a.length;i+=8192)b+=String.fromCharCode(...a.subarray(i,i+8192));return btoa(b);}
$('replayStart').addEventListener('click',async()=>{
 if(busy||!ready||!$('replayConfirm').checked||!project)return;const e=epoch,f=$('replayFile').files[0];if(!f)return;
 busy=true;controls();text('replayProgress','正在检查并提交新遥测…');
 try{const r=await api(base+'replay',{method:'POST',headers:{'Content-Type':'application/octet-stream','X-AAS-Design-Metadata':enc(JSON.stringify({id:project,filename:f.name,format:{encoding:'auto',delimiter:'auto',sheet:$('replaySheet').value||null},confirm:true}))},body:f});if(e!==epoch)return;task={id:r.task_id,type:'replay',replay_id:r.replay_id};poll(e);}
 catch(err){if(e===epoch){busy=false;controls();text('replayProgress',err.message,true);}}
});
async function cancelTask(){
 if(!task)return;
 const running=task;
 try{
  await api('/api/task-cancel',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({task_id:running.id,confirm:true})});
  if(task===running)showCancel(false);
 }catch(err){
  if(task===running)text(running.type==='replay'?'replayProgress':'frozenProgress',err.message,true);
 }
}
$('frozenCancel').addEventListener('click',cancelTask);
$('replayCancel').addEventListener('click',cancelTask);
window.AASFrozenRun={open,close};
})();
