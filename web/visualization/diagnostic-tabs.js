(function () {
  'use strict';
  const tablist = document.getElementById('detectionTabs');
  const required = {
    configure: document.getElementById('config'),
    review: document.getElementById('auditPanel'),
    compare: document.getElementById('designRunPanel'),
    replay: document.getElementById('replayPanel')
  };
  function available(key) {
    if (key === 'import' || key === 'projects') return true;
    return Boolean(required[key] && !required[key].hidden);
  }
  const tabs = window.AASWorkbenchTabs.create(tablist, available);
  const shortcuts = Array.from(document.querySelectorAll('[data-detection-tab]'));
  function sync() {
    tabs.refresh(available('configure') ? 'configure' : 'import');
    shortcuts.forEach(button => { button.disabled = !available(button.dataset.detectionTab); });
  }
  shortcuts.forEach(button => {
    button.addEventListener('click', () => tabs.select(button.dataset.detectionTab, true));
  });
  const observer = new MutationObserver(sync);
  Object.values(required).forEach(panel => observer.observe(panel, { attributes: true, attributeFilter: ['hidden'] }));
  sync();
  window.AASDetectionTabs = tabs;
})();
