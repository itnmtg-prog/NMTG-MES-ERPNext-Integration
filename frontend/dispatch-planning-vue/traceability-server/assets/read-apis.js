(() => {
  const localFetch = window.fetch.bind(window);
  const planningPrefix = '/api/dispatch-planning/';
  const traceabilityPrefix = planningPrefix + 'traceability/';
  const readPaths = new Set([
    planningPrefix + 'rows',
    planningPrefix + 'uploaded-search'
  ]);

  // The archived bundle uses the shared URLs. Only redirect its read calls.
  window.fetch = (input, options) => {
    if (typeof input !== 'string' || (options?.method || 'GET').toUpperCase() !== 'GET') {
      return localFetch(input, options);
    }
    const url = new URL(input, window.location.href);
    if (url.origin === window.location.origin &&
        (readPaths.has(url.pathname) || url.pathname.startsWith(planningPrefix + 'fg-journey/'))) {
      url.pathname = traceabilityPrefix + url.pathname.slice(planningPrefix.length);
      return localFetch(url, options);
    }
    return localFetch(input, options);
  };
})();
