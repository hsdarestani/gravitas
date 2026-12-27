(() => {
  let generation = 0;
  async function refresh() {
    const request = ++generation;
    document.querySelector('[data-gq-editor-link]')?.remove();
    const paths = {'/':'home','/site':'home','/index':'home','/topics':'topics',
      '/learn':'learn','/community':'community','/lab':'lab','/education':'education','/about':'about','/support':'support'};
    const banner = document.querySelector('[aria-label="Environment"]');
    const path = location.pathname.replace(/\.html$/, '');
    const slug = path==='/topic' ? new URLSearchParams(location.search).get('slug') :
      path==='/topic-answer-that-looked-right' ? 'answer-that-looked-right' : null;
    let page = paths[location.pathname.replace(/\.html$/, '').replace(/\/$/, '') || '/'];
    if (!banner || (!page && !slug)) return;
    if (location.hostname !== 'staging.graviquest.com' && !banner.hasAttribute('data-staging-support')) return;
    try {
      const response = await fetch('/api/release-center/visual/', {cache: 'no-store', credentials: 'same-origin'});
      if (!response.ok) return;
      const catalog=await response.json();
      if (request !== generation || !catalog.capabilities?.author) return;
      if(slug)page=catalog.pages.find(p=>p.slug===slug)?.id;
      if(!page)return;
      const link = document.createElement('a');
      link.dataset.gqEditorLink = '';
      link.href = '/workspace/core/copy-studio?' + new URLSearchParams({page,lang:document.documentElement.lang || 'en',section:location.hash.slice(1)});
      link.textContent = 'Edit Page';
      link.style.marginInlineStart = '1em';
      banner.append(link);
    } catch {
      // The public page does not depend on the authenticated editor.
    }
  }
  window.addEventListener('gq:navigation', refresh);
  refresh();
})();
