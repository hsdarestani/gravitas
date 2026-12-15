import {call} from './ws-platform.js?v=20261016-task1&patch=20261027reliability1';

const base = '/platform/admin/pulsar/';
const tabs = {overview:'Overview', requests:'Live requests', ratings:'Feedback', knowledge:'Knowledge', memory:'Memory',
  providers:'Providers & costs', evaluation:'Evaluation', diagnostics:'Diagnostics'};
const timeline = {input:'User input', intent:'Intent detection', assembly:'Context assembly', retrieval:'Retrieval',
  selection:'Context selection', routing:'Model routing', inference:'Inference', tools:'Tools and validation', response:'Response'};
const labels = {question:'Original question', selected_history:'Selected conversation history',
  memory_and_continuity_prefix:'Continuity text and included memory', dispatched_system:'Dispatched system instructions',
  dispatched_user:'Dispatched user context', provider_response:'Provider output', response:'Delivered response', feedback_reason:'Feedback explanation'};
const contentDescriptions = {
  available: 'Redacted content is available for this request.',
  restricted: 'You do not have access to view content for this request.',
  pending: 'This request is still running. Reopen the trace after it completes.',
  metadata_only: 'Only metadata was recorded. No prompts, context, or responses can be recovered for this request.',
  unavailable: 'No request content is available.',
};
const errors = {pulsar_control_unavailable:'The Control Center is unavailable on this environment.',
  core_admin_required:'Core administrator access is required.', content_permission_required:'Sensitive-content access is required.',
  evaluation_cooldown:'An evaluation was started recently. Wait briefly before starting another.',
  evaluation_budget_reserved:'The current production budget cannot cover these calls while preserving the acceptance reserve.',
  production_budget_unavailable:'The production budget could not be read.', production_provider_unavailable:'The production model gateway is unavailable.',
  invalid_dates:'Choose a valid date range of up to 31 calendar days.'};
const esc = value => String(value ?? '').replace(/[&<>"']/g, char => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[char]));
const json = value => `<pre class="pulsar-json">${esc(JSON.stringify(value, null, 2))}</pre>`;
const pretty = value => String(value || '').replaceAll('_', ' ');
const number = (value, digits=1) => value == null ? '—' : new Intl.NumberFormat(undefined, {maximumFractionDigits:digits}).format(value);
const ms = value => value == null ? '—' : `${number(value)} ms`;
const pct = value => value == null ? '—' : `${number(value * 100)}%`;
const usd = value => value == null ? '—' : `$${number(value, 6)}`;
const date = value => value ? new Date(value).toLocaleString(undefined, {timeZone:'UTC', dateStyle:'medium', timeStyle:'short'}) : '—';
const empty = text => `<p class="pulsar-empty">${esc(text)}</p>`;
const button = (label, action, value='', cls='ghost') => `<button type="button" class="g-btn ${cls}" data-pulsar="${action}" data-pulsar-value="${esc(value)}">${esc(label)}</button>`;
const pill = value => `<span class="status pulsar-state" data-state="${esc(value)}">${esc(pretty(value) || 'unavailable')}</span>`;
const panel = (heading, content) => `<section class="panel pulsar-panel"><header class="panel-head"><h3>${esc(heading)}</h3></header>${content}</section>`;
const selectOptions = (values, selected) => Object.entries(values).map(([v, name]) => `<option value="${esc(v)}"${v===selected?' selected':''}>${esc(name)}</option>`).join('');
const table = (headers, rows, message) => !rows.length ? empty(message) : `<div class="pulsar-table" tabindex="0" role="region" aria-label="${esc(headers[0])} table"><table><thead><tr>${headers.map(name=>`<th scope="col">${esc(name)}</th>`).join('')}</tr></thead><tbody>${rows.map(row=>`<tr>${row.map(cell=>`<td>${cell}</td>`).join('')}</tr>`).join('')}</tbody></table></div>`;
const metric = (label, value, note='') => `<div class="panel pulsar-metric"><span>${esc(label)}</span><strong>${esc(value)}</strong>${note?`<small>${esc(note)}</small>`:''}</div>`;
const group = (rows, key) => table(['Group', 'Requests'], rows.map(row=>[esc(key(row)), number(row.total, 0)]), 'No activity in this period.');
const dismissOnNavigate = new Set(['overview', 'requests', 'ratings', 'providers', 'diagnostics']);

class PulsarControl extends HTMLElement {
  tab = 'overview';
  filters = {period:'24h'};
  search = {};
  active = true;
  cursor = null;
  currentRequest = null;
  sequence = 0;
  loading = false;

  connectedCallback() {
    this.innerHTML = `<section class="pulsar-control" aria-label="Pulsar Control Center"><div class="pulsar-heading">
      <div><h2>Pulsar Control Center</h2><p>Trace requests, inspect model context, and evaluate retrieval in Core Admin.</p></div></div>
      <nav class="pulsar-tabs" aria-label="Pulsar Control Center sections"></nav>
      <div class="pulsar-filters"></div><p class="pulsar-feedback" role="status" aria-live="polite"></p>
      <div class="pulsar-results"></div><section class="pulsar-inspector" hidden aria-label="Context inspector"></section></section>`;
    this.nav = this.querySelector('nav');
    this.controls = this.querySelector('.pulsar-filters');
    this.results = this.querySelector('.pulsar-results');
    this.inspector = this.querySelector('.pulsar-inspector');
    this.feedback = this.querySelector('.pulsar-feedback');
    this.addEventListener('click', this.onClick);
    this.addEventListener('submit', this.onSubmit);
    this.addEventListener('change', this.onChange);
    this.setTab(new URLSearchParams(location.hash.slice(1)).get('section'), false);
    this.timer = setInterval(() => {
      if (this.active && this.tab==='requests' && !document.hidden && !this.loading && !this.cursor && !this.currentRequest) this.load(true);
    }, 8000);
  }

  disconnectedCallback() {
    clearInterval(this.timer);
    this.sequence++;
    this.removeEventListener('click', this.onClick);
    this.removeEventListener('submit', this.onSubmit);
    this.removeEventListener('change', this.onChange);
  }

  send(path, method='GET', value) { return call(base+path, {method, body:value, timeoutMs:method==='GET'?16000:115000}); }
  report(error) { this.feedback.textContent = errors[error.code] || error.message; }

  setTab(value, update=true) {
    this.tab = Object.hasOwn(tabs, value) ? value : 'overview';
    this.cursor = null;
    this.search = {};
    this.closeInspector();
    if (update) {
      const params = new URLSearchParams(location.hash.slice(1));
      params.set('section', this.tab);
      history.replaceState(null, '', location.pathname + location.search + '#' + params);
    }
    this.nav.innerHTML = Object.entries(tabs).map(([id,name])=>`<button type="button" class="tab" data-pulsar="tab" data-pulsar-value="${id}"${id===this.tab?' aria-current="page"':''}>${name}</button>`).join('');
    this.renderFilters();
    this.load();
  }

  renderFilters() {
    const period = this.filters.period;
    const dates = dismissOnNavigate.has(this.tab) ? `<label>Period (UTC)<select name="period">${selectOptions({today:'Today', '24h':'Last 24 hours', '7d':'Last 7 days', '30d':'Last 30 days', custom:'Custom dates'}, period)}</select></label>${period==='custom'?`<label>From<input type="date" name="start" value="${esc(this.filters.start)}" required></label><label>Through<input type="date" name="end" value="${esc(this.filters.end)}" required></label>`:''}` : '';
    const requests = ['requests', 'diagnostics'].includes(this.tab) ? `<label>Search<input type="search" name="q" placeholder="Request ID, run ID, model or error" value="${esc(this.search.q)}"></label>
      <label>Surface<input name="surface" list="pulsar-surfaces" placeholder="All surfaces" value="${esc(this.search.surface)}"><datalist id="pulsar-surfaces">${['public','core','workspace','telegram','education','learning','lab_coach','lab_controller','evaluation','forum_moderation'].map(s=>`<option value="${s}"></option>`).join('')}</datalist></label>
      <label>Status<select name="status">${selectOptions({'':'All statuses', running:'Running', completed:'Completed', failed:'Failed', waiting:'Waiting', cancelled:'Cancelled'}, this.search.status)}</select></label>`:'';
    const knowledge = this.tab==='knowledge' ? `<label>Search<input name="q" type="search" value="${esc(this.search.q)}" placeholder="Title, path or retrieval question"></label>
      <label>Mode<select name="mode">${selectOptions({inventory:'Source inventory', search:'Retrieval preview'}, this.search.mode)}</select></label>
      <label>Source type<select name="kind">${selectOptions({'':'All public sources', page:'Pages', topic:'Topics', translation:'Translations', essay:'Essays', lab:'Labs', workspace:'Authorized workspace'}, this.search.kind)}</select></label>
      <label>Current page<input name="page" value="${esc(this.search.page)}" placeholder="/"></label>
      <label>Language<select name="language">${selectOptions({en:'English',fa:'Persian',de:'German'}, this.search.language)}</select></label>`:'';
    const feedbackFilters = this.tab==='ratings' ? [
      ['surface','Surface'], ['provider','Provider'], ['model','Model'], ['version','Pulsar version'], ['retrieval_strategy','Retrieval strategy'],
    ].map(([field,label])=>`<label>${label}<input name="${field}" value="${esc(this.search[field])}" placeholder="All"></label>`).join('') : '';
    this.controls.innerHTML = dates||requests||knowledge||feedbackFilters ? `<form data-role="filters">${dates}${requests}${knowledge}${feedbackFilters}<button class="g-btn primary" type="submit">${this.tab==='knowledge'?'Search':'Apply'}</button>
      ${this.tab==='requests'?`<label class="pulsar-check"><input name="refresh" type="checkbox" ${this.active?'checked':''}> Live refresh</label>`:''}</form>` : '';
  }

  async load(quiet=false) {
    const seq = ++this.sequence;
    const tab = this.tab;
    const params = new URLSearchParams({...this.filters, ...this.search});
    if (this.cursor != null) params.set(tab==='knowledge'?'offset':'before', this.cursor);
    if (tab==='diagnostics') params.set('diagnostics', '1');
    const route = tab==='diagnostics'?'requests':tab==='ratings'?'feedback':tab;
    this.loading = true;
    if (!quiet) {
      this.feedback.textContent = 'Loading…';
      this.results.innerHTML = '';
    }
    try {
      const data = await this.send(`${route}/?${params}`);
      if (seq!==this.sequence || !this.isConnected) return;
      if (quiet && (this.results.contains(document.activeElement) || this.currentRequest)) return;
      this.results.innerHTML = this[tab==='diagnostics'?'requests':tab](data);
      this.feedback.textContent = '';
    } catch (error) {
      if (seq===this.sequence && this.isConnected) this.report(error);
    } finally {
      if (seq===this.sequence) this.loading = false;
    }
  }

  overview(data) {
    const m = data.metrics, p = data.previous;
    const delta = (a,b, format=number) => a==null || b==null ? '' : `${format(a-b)} change vs previous period`;
    const rowMax = Math.max(1,...data.series.map(bucket=>bucket.total));
    const chart = data.series.length ? `<div class="pulsar-chart" aria-label="Requests by ${esc(data.series_unit)}" style="--buckets:${data.series.length}">${data.series.map(bucket=>`<button class="pulsar-bar" type="button" data-pulsar="bucket" data-pulsar-value="${esc(bucket.bucket)}" aria-label="${esc(date(bucket.bucket))} UTC, ${bucket.total} requests, ${bucket.failed} failed" title="${esc(date(bucket.bucket))} UTC · ${bucket.total} requests"><span style="height:${bucket.total/rowMax*100}%"><i style="height:${bucket.failed/bucket.total*100}%"></i></span></button>`).join('')}</div><div class="pulsar-chart-axis"><span>${esc(date(data.series[0].bucket))} UTC</span><span>${esc(date(data.series.at(-1).bucket))} UTC</span></div><p class="pulsar-chart-value" role="status"></p>` : empty('No requests recorded in this period.');
    return `<div class="pulsar-kpis">${metric('Requests',number(m.total,0),delta(m.total,p.total))}${metric('Successful',number(m.successful,0),pct(m.success_rate))}
      ${metric('Failed',number(m.failed,0),delta(m.failed,p.failed))}${metric('Active now',number(data.active,0),'Observed starts within five minutes')}
      ${metric('Identified users',number(m.users,0),'Anonymous visitors are excluded')}${metric('Average response',ms(m.average_ms),delta(m.average_ms,p.average_ms,ms))}</div>
      ${panel('Request activity', chart)}<div class="pulsar-pair">${panel('Latency and context', `<div class="pulsar-kpis pulsar-inner">${metric('P50',ms(m.p50_ms))}${metric('P95',ms(m.p95_ms))}${metric('P99',ms(m.p99_ms))}${metric('Average retrieval',ms(m.retrieval_ms))}${metric('Average provider',ms(m.provider_ms))}${metric('Average context',m.context_chars==null?'—':number(m.context_chars,0)+' chars')}</div><p class="pulsar-note">Percentiles use ${number(m.latency_sample,0)} of ${number(m.latency_count,0)} recorded timings.</p>`)}
      ${panel('Usage', `<div class="pulsar-kpis pulsar-inner">${metric('Input tokens',number(m.input_tokens,0),`${m.input_samples} measured requests`)}${metric('Output tokens',number(m.output_tokens,0),`${m.output_samples} measured requests`)}${metric('Estimated cost',usd(m.estimated_cost),`${m.cost_samples} priced requests`)}${metric('Daily quota',data.budget?`${number(data.budget.daily,0)} / ${number(data.budget.limit,0)}`:'—','Production model gateway')}</div><p class="pulsar-note">— indicates unavailable telemetry. ${data.capture_enabled?'Redacted content capture is enabled.':'Content capture is disabled.'} ${data.content_permission_granted?'Your account has permission to inspect eligible records.':'Your account lacks the content inspection permission.'} Records are retained for ${data.retention_days} days.</p>`)}</div>
      <div class="pulsar-pair">${panel('Surfaces', group(data.surfaces,r=>r.surface))}${panel('Providers and models', group(data.providers,r=>[r.provider,r.model].filter(Boolean).join(' · ') || 'Unavailable'))}${panel('Error distribution',group(data.errors,r=>pretty(r.error_code)))}${panel('Lab usage events',group(data.lab_events,r=>pretty(r.kind)))}</div>`;
  }

  requests(data) {
    const diagnostic = this.tab==='diagnostics';
    return panel(diagnostic?'Errors and fallback events':'Request monitor',
      table(['UTC time','Request / run','Surface','Status','Provider / model','Context','Latency','Tokens',...(diagnostic?['Diagnostic']:[])], data.requests.map(row=>[
        esc(date(row.started_at)), button(row.request_id.slice(0,12),'inspect',row.request_id)+`<small>${esc(row.run_id||'')}</small>`,
        esc(row.surface), pill(row.status), `${esc(row.provider||'—')}<small>${esc(row.model||'')}</small>`, number(row.context_chars,0),
        ms(row.latency_ms), `${number(row.input_tokens,0)} / ${number(row.output_tokens,0)}`,
        ...(diagnostic?[`${esc(pretty(row.error_code)||'Fallback')} ${row.fallback?pill('fallback'):''}`]:[])
      ]), diagnostic?'No recorded errors or fallbacks match these filters.':'No observed requests match these filters.')+
      `<div class="pulsar-page">${this.cursor?button('Newest','newest'):''}${data.next!=null?button('Older requests','next',data.next):''}</div>`);
  }

  ratings(data) {
    const m = data.metrics;
    const counts = row => [number(row.rated,0), number(row.likes,0), number(row.dislikes,0), pct(row.rated ? row.likes/row.rated : null)];
    const byGroup = (title, rows, label) => panel(title, table(
      ['Group','Rated','Likes','Dislikes','Positive'], rows.map(row=>[esc(label(row)), ...counts(row)]), 'No ratings match these filters.'));
    return `<div class="pulsar-kpis">${metric('Rated responses',number(m.rated,0))}${metric('Likes',number(m.likes,0))}
      ${metric('Dislikes',number(m.dislikes,0))}${metric('Positive feedback',pct(m.positive_rate))}
      ${metric('Feedback rate',pct(m.observed_feedback_rate),`${number(m.observed_responses,0)} observed eligible responses`)}</div>
      <p class="pulsar-note">The rate uses observed responses. Feedback is available here for up to ${data.retention_days} days.</p>
      ${panel('Feedback over time',table(['UTC time','Rated','Likes','Dislikes','Positive'],data.series.map(row=>[esc(date(row.bucket)),...counts(row)]),'No ratings in this period.'))}
      <div class="pulsar-pair">${byGroup('Provider, model and Pulsar version',data.models,row=>[row.provider,row.model,row.version].filter(Boolean).join(' · ') || 'Unavailable')}
      ${byGroup('Retrieval strategy',data.strategies,row=>pretty(row.retrieval_strategy) || 'Unavailable')}</div>
      ${panel('Frequently reported problems',table(['Problem','Reports'],data.issues.map(row=>[esc(data.issue_labels[row.issue]),number(row.total,0)]),'No problems selected.'))}
      ${panel('Recent negative feedback',table(['UTC time','Response','Surface','Provider / model','Problem'],data.recent_negative.map(row=>[
        esc(date(row.rated_at)), row.can_inspect ? button(row.response_id.slice(0,12),'inspect',row.response_id) : esc(row.response_id.slice(0,12)),
        esc(row.surface), esc([row.provider,row.model].filter(Boolean).join(' · ')), esc(data.issue_labels[row.issue] || '—'),
      ]),'No dislikes in this period.'))}`;
  }

  async inspect(id) {
    this.currentRequest = id;
    this.inspector.hidden = false;
    this.inspector.innerHTML = `${button('Close inspector','close')}${empty('Loading request trace…')}`;
    this.inspector.scrollIntoView({block:'start'});
    this.inspector.querySelector('button').focus({preventScroll:true});
    try {
      const data = await this.send(`requests/${encodeURIComponent(id)}/`);
      if (this.currentRequest!==id || !this.isConnected) return;
      this.inspector.innerHTML = `<header class="pulsar-inspector-head"><div><h3>Context Inspector</h3><code>${esc(data.request_id)}</code></div>${button('Close inspector','close')}</header>
        <p>${pill(data.status)} ${esc(data.surface)} · ${esc(date(data.started_at))} UTC · ${esc(ms(data.latency_ms))}</p>
        <p class="pulsar-note">${esc(data.provider||'Provider unavailable')}${data.model?' · '+esc(data.model):''}${data.run_id?' · Run '+esc(data.run_id):''}</p>
        <div class="pulsar-timeline" aria-label="Execution timeline">${Object.entries(timeline).map(([key,title])=>{
          const entries = data.steps[key];
          return `<details${key==='selection'&&entries?.length?' open':''}><summary><span>${title}</span>${pill(entries?.at(-1)?.status||'unobserved')}</summary>${entries?.length?json(entries):empty('This step has no recorded evidence.')}</details>`;
        }).join('')}</div><aside class="pulsar-private"><p>${esc(contentDescriptions[data.content_state] || contentDescriptions.unavailable)} ${data.content_state==='available'&&data.capture==='partial'?'Some content was redacted or shortened.':''}</p>
        ${data.content_state==='available' || data.has_feedback_reason?button('Reveal recorded content','reveal',id):''}<div class="pulsar-content"></div></aside>`;
      this.inspector.querySelector('button').focus({preventScroll:true});
    } catch (error) {
      if (this.currentRequest===id) this.inspector.innerHTML = button('Close inspector','close')+empty(errors[error.code]||error.message);
    }
  }

  closeInspector() {
    this.currentRequest = null;
    if (this.inspector) {
      this.inspector.innerHTML = '';
      this.inspector.hidden = true;
    }
  }

  knowledge(data) {
    return panel(this.search.mode==='search'?'Retrieval results':'Published source inventory',
      `${data.latency_ms==null ? '' : `<p class="pulsar-note">Provider-free ranking · ${esc(ms(data.latency_ms))}</p>`}
      ${data.sources.map(source=>`<details class="pulsar-source"><summary><strong>${esc(source.title||source.url)}</strong><small>${esc(source.kind)} · ${esc(source.language||'Language unavailable')}${source.score==null?'':` · score ${number(source.score,4)}`}${source.duplicate_count>1?` · ${source.duplicate_count} matching checksums`:''}</small></summary>
      <dl><dt>Source</dt><dd>${esc(source.source_id)}</dd><dt>URL</dt><dd>${esc(source.url)}</dd><dt>Revision</dt><dd>${esc(source.revision)}</dd><dt>Checksum</dt><dd><code>${esc(source.checksum||'Unavailable')}</code></dd><dt>Availability</dt><dd>${esc(pretty(source.publication))}</dd>${source.entry_id?`<dt>Semantic index</dt><dd>${esc(source.indexed_at?date(source.indexed_at)+' UTC':'Unavailable')}</dd><dt>Text eligible</dt><dd>${source.retrieval_eligible?'Yes, with live ACLs':'No extractable text'}</dd>`:''}<dt>Source timestamp</dt><dd>${esc(source.updated?date(source.updated)+' UTC':'Unavailable')}</dd></dl>${source.entry_id?(data.can_inspect_content?button('Reveal indexed text','knowledge-content',source.entry_id):'')+'<div class="pulsar-knowledge-content"></div>':`<pre class="pulsar-json">${esc(source.text)}</pre>`}</details>`).join('') || empty('No eligible sources match your query.')}
      <div class="pulsar-page">${this.cursor?button('First page','newest'):''}${data.next!=null?button('Next sources','next',data.next):''}</div>
      ${(data.other_sources||[]).map(item=>`<p class="pulsar-note"><strong>${esc(item.kind)}</strong> · ${esc(item.availability)}</p>`).join('')}`);
  }

  memory(data) {
    return `<p class="pulsar-note">Your records in the permitted scope. Selection and context utilization appear on the request trace when recorded.</p>
      ${panel('Conversation threads', table(['Thread','Surface','Status','Last run',''],data.threads.map(row=>[number(row.id,0),esc(row.current_surface),pill(row.status),esc(date(row.last_run_at)),button('View run history','thread',row.id)]),'No threads for this account.'))}
      ${panel('Long-term memory', table(['Memory','Kind','Status','Expires','Scope',''],data.memories.map(row=>[number(row.id,0),esc(row.kind),pill(row.expires_at&&Date.parse(row.expires_at)<=Date.now()?'expired':row.is_active?'active':'inactive'),esc(row.expires_at?date(row.expires_at):'No expiry'),esc(Object.entries(row.scope).map(([k,v])=>`${pretty(k)} ${v}`).join(' · ')||'User'),data.can_inspect_content?button('Inspect','memory',row.id):'']),'No scoped memory entries for this account.'))}<div class="pulsar-memory-detail"></div>`;
  }

  providers(data) {
    const gateway = data.gateway, budget = gateway.budget;
    return `${panel('Production inference gateway', `<p class="pulsar-note">${esc(gateway.provider)} ${pill(gateway.configured?'configured':'unavailable')} · ${gateway.connect_timeout_seconds}s connect / ${gateway.read_timeout_seconds}s read timeout</p>
      <div class="pulsar-kpis pulsar-inner">${metric('Calls today',number(budget?.daily,0),`Daily cap ${number(gateway.daily_limit,0)}`)}${metric('Daily quota remaining',number(budget?.remaining,0),'Resets at 00:00 UTC')}${metric('Burst remaining',number(budget?.burst_remaining,0),`${gateway.burst_limit} calls per minute`)}</div>
      ${table(['Tier','Model'],Object.entries(gateway.tiers).map(([tier,model])=>[esc(tier),esc(model||'Unavailable')]),'No model tiers configured.')}`)}
      ${panel('Other runtime providers',table(['Provider','Configured'],data.providers.map(item=>[esc(item.provider),pill(item.configured?'configured':'unavailable')]),'No provider configuration returned.'))}
      ${panel('Measured traffic by provider and model',table(['Provider / model','Requests','Successful','Failed','Fallbacks','Average provider latency','Tokens in / out','Estimated cost'],data.usage.map(item=>[`${esc(item.provider)}<small>${esc(item.model)}</small>`,number(item.requests,0),number(item.successful,0),number(item.failed,0),number(item.fallback,0),esc(ms(item.average_ms)),`${number(item.input_tokens,0)} / ${number(item.output_tokens,0)}`,usd(item.estimated_cost)]),'No provider calls match this period.'))}`;
  }

  evaluation(data) {
    return `${panel('Offline retrieval benchmark', `<p class="pulsar-note">Runs the existing public question bank against the current published corpus without inference. Hit rates are keyword and source proxies.</p><div class="pulsar-page">${button('Run offline benchmark','offline','','primary')}</div>`)}
      ${panel('Live model comparison', data.can_run_live?`<form data-role="live"><label>Question<select name="case">${data.cases.map(item=>`<option value="${esc(item.id)}">${esc(item.question)}</option>`).join('')}</select></label>
      <label>Context strategy<select name="strategy">${selectOptions(Object.fromEntries(data.strategies.map(strategy=>[strategy,pretty(strategy)])))}</select></label><label>Model tiers<select name="tiers"><option value="general">General</option><option value="fast,general">Fast and general</option><option value="general,deep">General and deep</option></select></label>
      <label class="pulsar-check"><input name="confirm" type="checkbox" required> Use production quota for this test</label><button class="g-btn ghost" type="submit">Run live test</button></form><p class="pulsar-note">Selected models receive identical text. History and memory strategies use authored evaluation fixtures.</p>`:empty('Live inference requires separate execution permission.'))}
      <div class="pulsar-evaluation-result"></div>${panel('Benchmark history',data.history.length?data.history.map(item=>`<details class="pulsar-source"><summary><strong>${esc(item.action==='pulsar_live_evaluated'?'Live comparison':'Offline retrieval')}</strong><small>${esc(date(item.created_at))} UTC</small></summary>${json(item.detail)}</details>`).join(''):empty('No benchmark runs have been recorded here.'))}`;
  }

  async runEvaluation(value) {
    const target = this.querySelector('.pulsar-evaluation-result');
    const buttons = this.results.querySelectorAll('button');
    buttons.forEach(item=>item.disabled=true);
    target.innerHTML = empty(value.mode==='live'?'Running budgeted model calls…':'Ranking the published corpus…');
    try {
      const {result:r} = await this.send('evaluation/run/','POST',value);
      target.innerHTML = panel('Evaluation result', r.ranked_cases==null ? json(r) : `<div class="pulsar-kpis pulsar-inner">${metric('Hit@1',pct(r.hit_at_1))}${metric('Hit@5',pct(r.hit_at_5))}${metric('MRR',number(r.mrr,4),r.mrr_delta==null?'':`Change ${number(r.mrr_delta,4)}`)}${metric('P95 retrieval',ms(r.p95_ms))}${metric('Exact source Hit@5',pct(r.exact_source_hit_at_5),`${r.exact_source_cases} authored cases`)}</div><details class="pulsar-source"><summary><strong>Ranked cases</strong></summary>${json(r.cases)}</details>`);
    } catch (error) {target.innerHTML=empty(errors[error.code]||error.message);}
    finally {buttons.forEach(item=>item.disabled=false);}
  }

  onClick = async event => {
    const target = event.target.closest('[data-pulsar]');
    if (!target || !this.contains(target)) return;
    const action = target.dataset.pulsar, value = target.dataset.pulsarValue;
    if (action==='tab') {this.setTab(value); this.nav.querySelector('[aria-current]').focus();}
    if (action==='next' || action==='newest') {this.cursor=action==='next'?value:null; this.load();}
    if (action==='bucket') this.querySelector('.pulsar-chart-value').textContent=target.getAttribute('aria-label');
    if (action==='inspect') this.inspect(value);
    if (action==='close') {
      const previous = this.currentRequest;
      this.closeInspector();
      [...this.results.querySelectorAll('[data-pulsar="inspect"]')].find(item=>item.dataset.pulsarValue===previous)?.focus();
    }
    if (action==='offline') this.runEvaluation({mode:'offline'});
    if (!['reveal','memory','thread','knowledge-content'].includes(action)) return;
    target.disabled = true;
    const output = action==='knowledge-content'?target.parentElement.querySelector('.pulsar-knowledge-content'):
      this.querySelector(action==='reveal'?'.pulsar-content':'.pulsar-memory-detail');
    try {
      if (action==='reveal') {
        const {content} = await this.send(`requests/${encodeURIComponent(value)}/content/`,'POST',{});
        output.innerHTML = Object.entries(content).map(([key,text])=>`<details class="pulsar-source"><summary><strong>${esc(labels[key]||pretty(key))}</strong></summary>${text.map(part=>{try { return json(JSON.parse(part)); } catch { return `<pre class="pulsar-json">${esc(part)}</pre>`; }}).join('')}</details>`).join('') || empty('No captured content was available.');
      } else if (action==='knowledge-content') {
        const {content} = await this.send(`knowledge/${encodeURIComponent(value)}/content/`,'POST',{});
        output.innerHTML = `<pre class="pulsar-json">${esc(content)}</pre>`;
      } else if (action==='memory') {
        const {content} = await this.send(`memory/${encodeURIComponent(value)}/content/`,'POST',{});
        output.innerHTML = panel('Memory entry',`<pre class="pulsar-json">${esc(content)}</pre>`);
      } else {
        const {turns} = await this.send(`threads/${encodeURIComponent(value)}/`);
        output.innerHTML = panel('Thread run history',table(['Run','Time','Surface','Status','Provider'],turns.map(row=>[esc(row.run_id),esc(date(row.created_at)),esc(row.surface),pill(row.status),esc(row.provider||'—')]),'No runs in the permitted scope.'));
      }
      if (output.isConnected) output.scrollIntoView({block:'nearest'});
    } catch (error) {output.innerHTML=empty(errors[error.code]||error.message);}
    finally {target.disabled=false;}
  };

  onSubmit = event => {
    const form = event.target;
    if (!['filters','live'].includes(form.dataset.role)) return;
    event.preventDefault();
    event.stopPropagation();
    const values = Object.fromEntries(new FormData(form));
    if (form.dataset.role==='live') {
      this.runEvaluation({mode:'live',case:values.case,strategy:values.strategy,tiers:values.tiers.split(','),confirmed:values.confirm==='on'});
      return;
    }
    if (values.period) this.filters = {period:values.period, ...(values.period==='custom'?{start:values.start,end:values.end}:{})};
    for (const key of ['period','start','end','refresh']) delete values[key];
    this.search = values;
    this.cursor = null;
    this.closeInspector();
    this.load();
  };

  onChange = event => {
    if (event.target.name==='refresh') this.active=event.target.checked;
    if (event.target.name==='period') {
      const values = Object.fromEntries(new FormData(event.target.form));
      for (const key of ['period','start','end','refresh']) delete values[key];
      this.search = values;
      this.filters.period=event.target.value;
      this.renderFilters();
      this.controls.querySelector('[name="period"]').focus();
    }
  };
}

customElements.define('pulsar-control', PulsarControl);
