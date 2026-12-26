// Only the initial visit and restored tabs may start a login. Background API
// errors during editing must never navigate away from an unsaved document.
(() => {
  const initial = location.pathname + location.search + location.hash;
  const entry = '/api/auth/workspace/start/?target=' + encodeURIComponent(initial);
  let identity;
  let checking = false;
  async function check() {
    if (checking) return;
    checking = true;
    try {
      const response = await fetch('/api/auth/me/', { credentials: 'same-origin', cache: 'no-store' });
      if (!response.ok) return;
      const data = await response.json();
      if (data.authenticated === false) {
        document.documentElement.hidden = true;
        location.replace(identity === undefined ? entry : '/login?local=1');
        return;
      }
      if (!data.authenticated || !data.user) return;
      const current = data.user.id ?? data.user.email;
      if (identity !== undefined && current !== identity) {
        location.reload();
        return;
      }
      identity = current;
      document.documentElement.hidden = false;
    } catch {
      // Do not mistake a network failure for an expired login.
    } finally {
      checking = false;
    }
  }
  window.addEventListener('pagehide', event => {
    if (event.persisted) document.documentElement.hidden = true;
  });
  window.addEventListener('pageshow', event => { if (event.persisted) check(); });
  document.addEventListener('visibilitychange', () => { if (!document.hidden) check(); });
  window.addEventListener('focus', check);
  check();
})();
