(globalThis.GQPages?.define || ((name, mount) => mount()))('ws/copy-published', function (pageLife) {
  const { fetch } = pageLife || globalThis;
// Only the public, approved site projection. No editor session or draft ID.
(() => {
  const page = (pageLife?.copyPage || document.currentScript?.dataset.copyPage)?.trim();
  if (!page || /^(undefined|null)$/i.test(page) || !/^[a-z0-9_-]+$/i.test(page)) return;
  if (!['staging.graviquest.com','graviquest.com'].includes(location.hostname)) return;
  fetch(`/api/release-center/copy/${encodeURIComponent(page)}/`, {credentials: 'omit'})
    .then(response => response.ok ? response.json() : null)
    .then(data => {
      if (pageLife?.signal.aborted || !data?.ok) return;
      for (const node of document.querySelectorAll('[data-visual-field], [data-visual-ref]')) {
        const key = node.dataset.visualField || node.dataset.visualRef;
        const value = data.values[key];
        if (typeof value !== 'string') continue;
        if (key === 'description') node.content = value;
        else if (key === 'hero_spacing') node.dataset.visualSpacing = value;
        else if (key === 'cta_link') node.setAttribute('href', value);
        else if (['aria-label','placeholder'].includes(node.dataset.visualAttribute))
          node.setAttribute(node.dataset.visualAttribute, value);
        else node.textContent = value;
      }
    }).catch(() => { /* Keep the shipped copy if the projection is unavailable. */ });
})();
});
