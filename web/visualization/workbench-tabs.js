/* Keep each workbench's forms mounted when switching steps. */
(function () {
  'use strict';
  function create(tablist, isAvailable) {
    const tabs = Array.from(tablist.querySelectorAll('[role="tab"]'));
    const lockedHints = tabs.map(tab => tab.title);
    const panels = tabs.map(tab => document.getElementById(tab.getAttribute('aria-controls')));
    let current = null;

    function select(key, focus = false) {
      const index = tabs.findIndex(tab => tab.dataset.tab === key);
      if (index < 0 || !isAvailable(key)) return false;
      current = key;
      tabs.forEach((tab, i) => {
        const selected = i === index;
        tab.disabled = !isAvailable(tab.dataset.tab);
        if (lockedHints[i]) tab.title = tab.disabled ? lockedHints[i] : '';
        tab.tabIndex = selected ? 0 : -1;
        tab.setAttribute('aria-selected', String(selected));
        panels[i].hidden = !selected;
      });
      if (focus) tabs[index].focus();
      return true;
    }

    function refresh(fallbackKey) {
      const available = tabs.filter(tab => isAvailable(tab.dataset.tab));
      if (!available.length) return;
      const next = isAvailable(current) ? current
        : available.find(tab => tab.dataset.tab === fallbackKey)?.dataset.tab || available[0].dataset.tab;
      select(next);
    }

    tablist.addEventListener('click', event => {
      const tab = event.target.closest('[role="tab"]');
      if (tab && tablist.contains(tab)) select(tab.dataset.tab, true);
    });
    tablist.addEventListener('keydown', event => {
      const enabled = tabs.filter(tab => !tab.disabled);
      const i = enabled.indexOf(event.target);
      if (i < 0) return;
      let index;
      switch (event.key) {
        case 'ArrowRight': index = (i + 1) % enabled.length; break;
        case 'ArrowLeft': index = (i + enabled.length - 1) % enabled.length; break;
        case 'Home': index = 0; break;
        case 'End': index = enabled.length - 1; break;
        default: return;
      }
      event.preventDefault();
      select(enabled[index].dataset.tab, true);
    });
    refresh();
    return { select, refresh, get current() { return current; } };
  }
  window.AASWorkbenchTabs = { create };
})();
