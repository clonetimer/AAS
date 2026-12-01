(() => {
  'use strict';

  const search = document.getElementById('torchLikeSearch');
  const results = document.getElementById('torchLikeResults');
  const count = document.getElementById('torchLikeCount');
  const revision = document.getElementById('torchLikeRevision');
  let catalog;
  let detectors = null;

  function element(tag, className, text) {
    const node = document.createElement(tag);
    node.className = className;
    node.textContent = text;
    return node;
  }

  function adapterStatus(adapter) {
    if (!adapter) return {label: '未接入 AAS'};
    if (!detectors) return {label: '本机状态未知'};
    const registered = detectors.get(adapter);
    if (!registered) return {label: '本机未注册'};
    const deps = registered.dependencies_status;
    if (deps?.installed === false) {
      const missing = Array.isArray(deps.missing) ? deps.missing.join('、') : '';
      return {label: missing ? '缺少依赖 · ' + missing : '缺少依赖', color: 'pg-warn'};
    }
    if (registered.health?.healthy === false) return {label: '适配器异常', color: 'pg-warn'};
    if (deps?.installed !== true) return {label: '本机状态未知'};
    return {label: 'AAS 已就绪', color: 'pg-ok', ready: true};
  }

  function resultRow(algorithm) {
    const row = document.createElement('li');
    row.className = 'pg-catalog-row';
    row.dataset.algorithmId = algorithm.id;
    const info = document.createElement('div');
    info.className = 'pg-catalog-info';
    info.append(element('strong', 'pg-catalog-name', algorithm.name),
                element('span', 'pg-catalog-category', algorithm.category));
    if (algorithm.id !== algorithm.name) {
      info.append(' ', element('code', 'pg-catalog-id', algorithm.id));
    }
    const parts = algorithm.path.split('/');
    const source = element('a', 'pg-catalog-path', '查看源码 · ' + parts[parts.length - 1]);
    source.href = 'https://github.com/clonetimer/torch_like/blob/' + catalog.revision + '/' +
                  parts.map(encodeURIComponent).join('/');
    source.title = algorithm.path;
    source.setAttribute('aria-label', '查看 ' + algorithm.name + ' 的源码 ' + algorithm.path);
    source.target = '_blank';
    source.rel = 'noopener noreferrer';
    info.append(source);

    const status = adapterStatus(algorithm.adapter);
    const actions = document.createElement('div');
    actions.className = 'pg-catalog-actions';
    actions.append(element('span', 'pg-catalog-status ' + (status.color || ''), status.label));
    if (status.ready) {
      const train = element('a', '', '用此算法训练');
      train.href = '/index.html#runner?algorithm=' + encodeURIComponent(algorithm.adapter);
      train.target = '_top';
      train.title = '在训练页面选择 ' + algorithm.name;
      actions.append(train);
    }
    row.append(info, actions);
    return row;
  }

  function normalize(value) {
    return value.normalize('NFKC').toLowerCase();
  }

  function render() {
    if (!catalog) return;
    const tokens = normalize(search.value).trim().split(/\s+/).filter(Boolean);
    const matches = catalog.algorithms.filter(algorithm => {
      const fields = [algorithm.name, algorithm.id, algorithm.category, algorithm.path,
                      algorithm.adapter, ...algorithm.keywords];
      const text = normalize(fields.join(' '));
      return tokens.every(token => text.includes(token));
    });
    results.replaceChildren(...matches.map(resultRow));
    if (!matches.length) {
      results.append(element('li', 'pg-catalog-message', '没有匹配的算法。请尝试其他关键词，或清空搜索查看全部。'));
    }
    count.textContent = tokens.length ? '匹配 ' + matches.length + ' / ' + catalog.algorithms.length + ' 项'
                                      : '共 ' + matches.length + ' 项';
  }

  document.addEventListener('aas:detector-registry', event => {
    const group = event.detail;
    detectors = group && !group.catalog_error && Array.isArray(group.items)
      ? new Map(group.items.map(item => [item.name, item]))
      : null;
    render();
  });
  search.addEventListener('input', render);

  async function loadCatalog() {
    try {
      const response = await fetch('torch-like-detection-catalog.json');
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (data.repository !== 'clonetimer/torch_like' || !/^[0-9a-f]{40}$/.test(data.revision) ||
          !Array.isArray(data.algorithms)) throw new Error();
      // Keep mapped AAS adapters in view even while the live registry is loading.
      data.algorithms.sort((a, b) => Number(Boolean(b.adapter)) - Number(Boolean(a.adapter)));
      catalog = data;
      revision.textContent = data.repository + ' · ' + data.revision.slice(0, 8);
      revision.title = data.revision;
      render();
    } catch {
      catalog = null;
      revision.textContent = '';
      count.textContent = '目录未加载';
      results.replaceChildren(element('li', 'pg-catalog-message', '读取本地算法目录失败，请刷新页面重试。'));
    }
  }
  loadCatalog();
})();
