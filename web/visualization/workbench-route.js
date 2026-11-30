(function () {
  'use strict';

  var modules = new Set(['browser', 'simulation', 'preprocess', 'runner', 'reports', 'plugins',
    'monitor', 'mechanism-workbench', 'diagnostic-design']);
  var projectId = /^[0-9a-f]{32}$/;

  // Post-login links carry only local module names and bounded identifiers.
  function parse(raw) {
    if (typeof raw !== 'string' || raw.length > 160) return null;
    var split = raw.indexOf('?');
    var key = split < 0 ? raw : raw.slice(0, split);
    if (!modules.has(key)) return null;
    var query = '';
    if (split !== -1) {
      var values = new URLSearchParams(raw.slice(split + 1));
      var count = Array.from(values).length;
      if (key === 'runner' && count === 1 && /^[a-z][a-z0-9_]{0,63}$/.test(values.get('algorithm') || '')) {
        query = '?algorithm=' + values.get('algorithm');
      } else if (key === 'mechanism-workbench' && count === 1 && projectId.test(values.get('project') || '')) {
        query = '?project=' + values.get('project');
      } else if (key === 'diagnostic-design' && count === 2 && projectId.test(values.get('source') || '') &&
                 /^[1-9]\d*$/.test(values.get('revision') || '') && Number.isSafeInteger(Number(values.get('revision')))) {
        query = '?source=' + values.get('source') + '&revision=' + values.get('revision');
      } else {
        return null;
      }
    }
    return {key: key, query: query, hash: key + query};
  }

  window.AASWorkbenchRoutes = {parse: parse};
})();
