/* Built-in cases use the same import, audit, project and training actions as an operator. */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const cases = {
    wheel: {
      equipment: '案例 · 飞轮温度异常（合成）',
      file: 'diagnostic-design-example.csv',
      description: '用 480 行转速和温度记录比较三种检测算法，查看各自的误报和漏报。',
      goal: '检查 rw_temp 与正常温度响应的偏离。',
      mechanism: '本项目所有正常工况，同一时刻 rw_temp 随 rw_speed 近似线性变化。',
      channels: {rw_speed: 'rpm', rw_temp: '°C'},
      label: 'label', context: 'mode', gap: 2
    },
    rig: {
      equipment: '案例 · UCI 液压台架（实测）',
      file: 'examples/uci-hydraulic/cycle-1788.csv',
      description: '用 600 个正常流量采样点建立参照。比较后可锁定算法，回放另一段降压记录。',
      goal: '检查两个流量测点相对于正常周期的偏离。',
      mechanism: 'FS1 和 FS2 为流量测点，单位 L/min，采样率 10 Hz。此参考周期的蓄能器压力为 130 bar。',
      channels: {FS1: 'L/min', FS2: 'L/min'},
      label: 'state_label', context: '', gap: 1
    }
  };
  let preparing = false;
  let edited = false;
  let replayVersion = 0;

  function occupied() {
    return $('file').files.length > 0 || !$('mechanismPrefillPanel').hidden ||
      !$('savedDetail').hidden || new URLSearchParams(location.search).has('project');
  }
  const recovery = {
    audit: ['configure', '返回设置重试审查', 'audit'],
    freeze: ['review', '返回审查重试冻结', 'freeze'],
    run: ['compare', '查看训练状态', 'designStart'],
    runtime: ['projects', '打开已存案例重查组件', 'projects']
  };
  let retryStage = null;
  function caseStatus(message, error = false, stage = null) {
    retryStage = stage;
    $('caseFeedback').hidden = !message;
    $('caseRecover').hidden = !stage;
    if (stage) $('caseRecover').textContent = recovery[stage][1];
    $('caseStatus').textContent = message;
    $('caseStatus').classList.toggle('dd-error', error);
  }
  $('caseRecover').addEventListener('click', () => {
    if (!retryStage) return;
    const [tab, , target] = recovery[retryStage];
    caseStatus('');
    window.AASDetectionTabs.select(tab, true);
    if (!$(target).disabled) $(target).focus();
  });
  function available() {
    const used = occupied();
    $('detectionCases').hidden = !$('mechanismPrefillPanel').hidden;
    $('loadProjectTelemetry').disabled = preparing || $('file').files.length > 0;
    $('caseNewWorkspace').hidden = !used || preparing;
    for (const id of ['detectionCase', 'runFlywheelCase', 'loadFlywheelCase']) $(id).disabled = used || preparing;
  }
  function changed(event) {
    if (preparing && event.isTrusted) edited = true;
  }
  document.addEventListener('input', changed);
  $('projects').addEventListener('click', changed);
  $('file').addEventListener('change', available);
  for (const el of [$('savedDetail'), $('mechanismPrefillPanel')]) {
    new MutationObserver(available).observe(el, {attributes: true, attributeFilter: ['hidden']});
  }
  async function sampleFile(path) {
    let response;
    try {
      response = await fetch(path, {credentials: 'same-origin'});
    } catch {
      throw new Error('无法读取内置数据文件。请重试。');
    }
    if (!response.ok) throw new Error('无法读取内置数据文件。请重试或检查安装包。');
    return new File([await response.blob()], path.split('/').pop(), {type: 'text/csv'});
  }
  function useFile(input, file) {
    const files = new DataTransfer();
    files.items.add(file);
    input.files = files.files;
    input.dispatchEvent(new Event('change', {bubbles: true}));
    return input.files[0];
  }
  function input(id, value) {
    const el = $(id);
    if (el.type === 'checkbox') el.checked = value;
    else el.value = value;
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  }
  function configure(sample, automatic) {
    for (const id of ['equipment', 'goal', 'mechanism']) input(id, sample[id]);
    input('timeColumn', 'time_s');
    input('labelColumn', sample.label);
    input('contextColumn', sample.context);
    input('embargo', sample.gap);
    for (const box of $('channels').querySelectorAll('[data-name]')) {
      const unit = sample.channels[box.dataset.name];
      box.checked = !!unit;
      if (!unit) continue;
      const field = box.closest('tr').querySelector('[data-unit-for]');
      field.value = unit;
      box.dispatchEvent(new Event('change', {bubbles: true}));
    }
    input('observable', automatic);
  }
  function requireCurrent(file) {
    if (edited || (file && $('file').files[0] !== file)) {
      throw new Error('输入已更改，已停止案例。可从当前步骤继续。');
    }
  }
  async function prepare(automatic) {
    if (preparing || occupied()) return;
    preparing = true;
    edited = false;
    available();
    const sample = cases[$('detectionCase').value];
    let assignedFile = null;
    let stage = null;
    try {
      caseStatus('正在载入' + sample.equipment + '…');
      const file = await sampleFile(sample.file);
      requireCurrent();
      if (occupied()) throw new Error('当前已有数据，请在新窗口运行案例。');
      assignedFile = useFile($('file'), file);
      const inspected = await window.AASDetectionInput.inspectFile();
      requireCurrent(assignedFile);
      if (!inspected) throw new Error($('fileStatus').textContent);
      configure(sample, automatic);
      if (!automatic) {
        caseStatus('');
        window.AASDetectionTabs.select('configure');
        if (sample === cases.wheel) {
          $('mechanismAssistant').open = true;
          $('observable').focus();
          $('observable').scrollIntoView({block: 'center'});
        }
        return;
      }
      stage = 'audit';
      caseStatus('正在审查案例的正常时段与数据划分…');
      const audited = await window.AASDetectionInput.auditConfig();
      requireCurrent(assignedFile);
      if (audited?.status !== 'REVIEW_REQUIRED') throw new Error($('auditSummary').textContent);
      stage = 'freeze';
      caseStatus('正在保存已核对的案例设置…');
      input('normalConfirmed', true);
      const project = await window.AASDetectionInput.freezeConfig();
      requireCurrent(assignedFile);
      if (!project) throw new Error($('freezeStatus').textContent);
      stage = 'run';
      const started = await window.AASDiagnosticRun.start(project.id);
      if (!started) {
        if ($('designStart').disabled) stage = 'runtime';
        const reason = $('designProgress').classList.contains('dd-error')
          ? $('designProgress').textContent : $('designRuntime').textContent;
        throw new Error(reason || '未能启动计算，请检查运行组件。');
      }
      caseStatus('');
    } catch (error) {
      // A failed download/import is retryable without clearing any operator file.
      if (!edited && assignedFile && $('file').files[0] === assignedFile && $('config').hidden) {
        $('file').value = '';
        $('file').dispatchEvent(new Event('change', {bubbles: true}));
      }
      caseStatus(error.message || '案例未完成，请重试。', true, edited ? null : stage);
    } finally {
      preparing = false;
      available();
    }
  }
  function updateCaseFiles() {
    const sample=cases[$('detectionCase').value];
    const link=$('telemetryExampleDownload'),kind=$('telemetryExampleKind'),help=$('telemetryExampleHelp'),replay=$('telemetryReplayDownload');
    if(sample===cases.rig){
      link.href='examples/uci-hydraulic/cycle-1788.csv';link.download='cycle-1788.csv';link.textContent='下载正常参照 CSV';
      kind.textContent='液压台架实测 · 130 bar 正常周期';
      help.textContent='正常参照：time_s（秒）、FS1/FS2（L/min）、state_label。采样率 10 Hz，600 行。另一个 115 bar 降压周期用于锁定模型后的独立回放。';
      replay.hidden=false;replay.href='examples/uci-hydraulic/cycle-1921.csv';replay.download='cycle-1921.csv';replay.textContent='下载 115 bar 降压回放 CSV';
    }else{
      link.href='diagnostic-design-example.csv';link.download='diagnostic-design-example.csv';link.textContent='下载飞轮示例遥测';
      kind.textContent='飞轮练习（合成数据）';
      help.textContent='飞轮练习使用 rw_speed（rpm）和 rw_temp（°C）。时间选 time_s，工况选 mode，异常标签选 label，隔离 2 秒。';
      replay.hidden=true;replay.removeAttribute('href');
    }
  }
  $('detectionCase').addEventListener('change', () => {
    const sample = cases[$('detectionCase').value];
    $('caseDescription').textContent = sample.description;
    $('loadFlywheelCase').textContent = sample === cases.wheel ? '用案例试用机理助手' : '载入案例设置';
    updateCaseFiles();caseStatus('');
  });
  updateCaseFiles();
  for (const id of ['audit', 'freeze', 'designStart']) {
    $(id).addEventListener('click', () => { if (!preparing) caseStatus(''); });
  }
  $('file').addEventListener('change', () => { if (!preparing) caseStatus(''); });
  $('runFlywheelCase').addEventListener('click', () => prepare(true));
  $('loadFlywheelCase').addEventListener('click', () => prepare(false));
  available();

  $('loadProjectTelemetry').addEventListener('click', async () => {
    const button = $('loadProjectTelemetry');
    if (button.hidden || button.disabled || preparing) return;
    preparing = true;
    edited = false;
    const sourceUrl = location.href;
    const message = $('mechanismPrefillStatus');
    available();
    let assignedFile = null;
    try {
      message.textContent = '正在载入项目配套遥测…';
      const file = await sampleFile('/api/v2/diagnostic-design/examples/project-telemetry.csv');
      if (button.hidden || location.href !== sourceUrl || $('file').files.length || edited) return;
      assignedFile = useFile($('file'), file);
      const inspected = await window.AASDetectionInput.inspectFile();
      requireCurrent(assignedFile);
      if (!inspected) throw new Error($('fileStatus').textContent);
      message.textContent = '已检查配套遥测。点击「带入已审核参量」核对测点与单位。';
    } catch (error) {
      if (button.hidden || location.href !== sourceUrl) return;
      if (!edited && assignedFile && $('file').files[0] === assignedFile && $('config').hidden) {
        $('file').value = '';
        $('file').dispatchEvent(new Event('change', {bubbles: true}));
      }
      message.textContent = error.message;
    } finally {
      preparing = false;
      available();
    }
  });

  document.addEventListener('aas-detection-project-opened', event => {
    replayVersion++;
    const {source, config} = event.detail;
    const rig = cases.rig;
    $('loadRigReplay').hidden = source.filename !== 'cycle-1788.csv' ||
      config.equipment !== rig.equipment || config.observations.length !== 2 ||
      !config.observations.every(channel => rig.channels[channel.name] === channel.unit);
    $('caseReplayStatus').textContent = '';
  });
  $('loadRigReplay').addEventListener('click', async () => {
    const button = $('loadRigReplay');
    if (button.hidden || button.disabled) return;
    const version = replayVersion;
    button.disabled = true;
    try {
      if ($('replayFile').files.length) throw new Error('已选回放文件。如需使用案例，请先清除原选择。');
      const file = await sampleFile('examples/uci-hydraulic/cycle-1921.csv');
      if (version !== replayVersion || $('replayFile').files.length) return;
      useFile($('replayFile'), file);
      input('replayConfirm', false);
      $('caseReplayStatus').textContent = '已载入同一台架的 115 bar 周期，核对后可开始回放。';
    } catch (error) {
      if (version === replayVersion) $('caseReplayStatus').textContent = error.message;
    } finally {
      button.disabled = false;
    }
  });
})();
