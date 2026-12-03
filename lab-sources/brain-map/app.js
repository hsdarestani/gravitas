(function(){
  'use strict';
  const manifest = window.BrainMapCapabilities;
  const bridge = window.GraviLab;
  const initial = () => ({view:'lateral', highlighted_regions:[], focused_region:'', previous_region:'',
    show_labels:true, show_connections:false, pathway_step:-1, playing:false});
  let state = {...initial(), revision:1};
  let timer = null;
  const svg = document.getElementById('cortex');
  const controls = document.getElementById('region-buttons');
  const stages = document.getElementById('pathway-stages');
  const entries = new Map();
  const get = id => document.getElementById(id);
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  for (const [id, info] of Object.entries(manifest.regions)) {
    const shape = get(id);
    shape.setAttribute('aria-label', info.label);
    const button = document.createElement('button');
    button.type = 'button';
    button.textContent = info.label;
    controls.append(button);
    const select = () => execute('highlight_region', {region_id:id});
    button.addEventListener('click', select);
    shape.addEventListener('click', select);
    shape.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); select(); }
    });
    entries.set(id, {shape, button});
  }
  for (const item of manifest.pathway) {
    const li = document.createElement('li');
    li.textContent = item.label;
    stages.append(li);
  }

  function render() {
    get('anatomy').hidden = state.view !== 'lateral';
    get('pathway').hidden = state.view !== 'visual_pathway';
    document.querySelectorAll('[data-view]').forEach(x => x.setAttribute('aria-pressed', String(x.dataset.view === state.view)));
    get('labels').setAttribute('aria-pressed', String(state.show_labels));
    get('connections').setAttribute('aria-pressed', String(state.show_connections));
    get('connections').disabled = state.view !== 'lateral';
    get('focus').disabled = state.view !== 'lateral' || !state.highlighted_regions.length;
    get('region-labels').toggleAttribute('hidden', !state.show_labels);
    get('cortical-connections').toggleAttribute('hidden', !state.show_connections);
    get('play').disabled = state.playing;
    get('pause').disabled = !state.playing;
    for (const [id, item] of entries) {
      const shown = state.highlighted_regions.includes(id);
      item.shape.classList.toggle('is-active', shown);
      item.shape.setAttribute('aria-pressed', String(shown));
      item.button.setAttribute('aria-pressed', String(shown));
    }
    const focused = entries.get(state.focused_region);
    if (focused && state.view === 'lateral') {
      const box = focused.shape.getBBox();
      const width = Math.max(box.width + 90, 260);
      const height = Math.max(box.height + 80, 175);
      svg.setAttribute('viewBox', [Math.max(0, box.x + box.width/2 - width/2),
        Math.max(0, box.y + box.height/2 - height/2), width, height].join(' '));
    } else {
      svg.setAttribute('viewBox', '0 0 640 400');
    }
    for (const [index, li] of Array.from(stages.children).entries()) {
      if (index === state.pathway_step) li.setAttribute('aria-current', 'step');
      else li.removeAttribute('aria-current');
    }
    const selected = state.view === 'visual_pathway' ? [manifest.pathway[state.pathway_step]].filter(Boolean)
      : (state.focused_region ? [state.focused_region] : state.highlighted_regions).map(id => manifest.regions[id]);
    get('observation-title').textContent = selected.map(x => x.label).join(' · ')
      || (state.view === 'visual_pathway' ? 'Primary visual pathway' : 'Select a region');
    get('observation-fact').textContent = selected.map(x => x.fact).join(' ')
      || (state.view === 'visual_pathway' ? 'Play or step through the route from the retina to primary visual cortex.'
        : state.show_connections ? 'Highlighted routes represent the flow toward temporal and parietal visual areas.'
          : 'Explore the lateral view or trace the primary visual pathway.');
  }

  function stop() {
    clearInterval(timer);
    timer = null;
    state.playing = false;
  }

  function changed() {
    state.revision += 1;
    render();
    bridge.publishControllerState(state);
  }

  function execute(command, args) {
    if (manifest.commands[command]?.effect === 'read') return;
    if (command === 'highlight_region' || command === 'highlight_regions' || command === 'focus_region') {
      stop();
      state.view = 'lateral';
      if (state.highlighted_regions[0]) state.previous_region = state.focused_region || state.highlighted_regions[0];
      state.focused_region = command === 'focus_region' ? args.region_id : '';
      state.highlighted_regions = args.region_ids || [args.region_id];
    } else if (command === 'clear_highlights') {
      if (state.highlighted_regions[0]) state.previous_region = state.focused_region || state.highlighted_regions[0];
      state.highlighted_regions = [];
      state.focused_region = '';
    } else if (command === 'set_view') {
      stop();
      state.view = args.view;
    } else if (command === 'show_labels' || command === 'show_connections') {
      state[command] = args.enabled;
    } else if (command === 'pause_animation') {
      stop();
    } else if (command === 'reset_visualization') {
      stop();
      state = {...initial(), revision:state.revision};
    } else if (command === 'animate_pathway') {
      stop();
      state.view = 'visual_pathway';
      if (args.mode === 'step') {
        state.pathway_step = (state.pathway_step + 1) % manifest.pathway.length;
      } else {
        state.pathway_step = 0;
        state.playing = true;
        timer = setInterval(() => {
          state.pathway_step += 1;
          if (state.pathway_step >= manifest.pathway.length - 1) stop();
          changed();
        }, manifest.limits.step_interval_ms);
      }
    }
    changed();
  }

  document.querySelectorAll('[data-view]').forEach(x => x.addEventListener('click', () => execute('set_view', {view:x.dataset.view})));
  get('labels').addEventListener('click', () => execute('show_labels', {enabled:!state.show_labels}));
  get('connections').addEventListener('click', () => execute('show_connections', {enabled:!state.show_connections}));
  get('focus').addEventListener('click', () => execute('focus_region', {region_id:state.highlighted_regions[0]}));
  get('clear').addEventListener('click', () => execute('clear_highlights', {}));
  get('reset').addEventListener('click', () => execute('reset_visualization', {}));
  get('play').addEventListener('click', () => execute('animate_pathway', {mode:motion.matches ? 'step' : 'play'}));
  get('pause').addEventListener('click', () => execute('pause_animation', {}));
  get('step').addEventListener('click', () => execute('animate_pathway', {mode:'step'}));
  bridge.registerController(manifest, () => state, execute);
  bridge.register({});
  render();
})();
