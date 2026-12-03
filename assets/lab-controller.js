/* Pulsar's browser command driver. Only the current isolated frame may reply. */
(function(){
  'use strict';
  const schema = 'graviquest.lab.v1';
  const maxSteps = 4;
  const commandId = /^[a-f0-9]{32}$/;

  function mount({frame, lab, host}) {
    const endpoint = '/api/labs/' + encodeURIComponent(lab.slug) + '/controller/';
    const lifecycle = new AbortController();
    const conversation = [];
    let pending = null;
    let connection = null;
    let state = null;
    let busy = false;

    function tag(name, cls, text) {
      const element = document.createElement(name);
      if (cls) element.className = cls;
      if (text) element.textContent = text;
      return element;
    }

    const title = tag('h2', 'lab-assistant-title', 'Pulsar');
    const introduction = tag('p', 'lab-assistant-intro', 'Ask Pulsar to show a brain region or trace the visual pathway.');
    const log = tag('div', 'lab-controller-log');
    log.setAttribute('role', 'log');
    log.setAttribute('aria-label', 'Pulsar conversation');
    const stateLabel = tag('p', 'lab-note', 'Connecting to the map…');
    stateLabel.setAttribute('role', 'status');
    const form = tag('form', 'lab-assistant-actions');
    const input = tag('input', 'lab-ask-input');
    input.type = 'text';
    input.maxLength = 450;
    input.setAttribute('aria-label', 'Ask Pulsar');
    input.placeholder = 'Show me the frontal lobe';
    const send = tag('button', 'lab-command', 'Ask');
    send.type = 'submit';
    send.disabled = true;
    const references = tag('div', 'lab-controller-sources');
    form.append(input, send);
    host.append(title, introduction, log, form, stateLabel, references);

    function add(role, text, provider) {
      conversation.push({role, text});
      if (conversation.length > 12) conversation.shift();
      const entry = tag('div', 'lab-controller-message');
      const name = role === 'user' ? 'You' : provider === 'script' ? 'Pulsar · map guide' : 'Pulsar';
      entry.dataset.provider = provider || '';
      entry.append(tag('strong', '', name), tag('p', '', text));
      log.append(entry);
      if (log.children.length > 40) log.firstElementChild.remove();
      log.scrollTop = log.scrollHeight;
    }

    function csrf() {
      const match = document.cookie.match(/(?:^|; )(?:gravitas_staging_csrftoken|csrftoken)=([^;]+)/);
      return match ? match[1] : '';
    }

    async function request(body) {
      const timeout = AbortSignal.timeout(body ? 32000 : 8000);
      const signal = AbortSignal.any([lifecycle.signal, timeout]);
      const config = {credentials:'same-origin', cache:'no-store', signal};
      if (body) Object.assign(config, {method:'POST',
        headers:{'Content-Type':'application/json','X-CSRFToken':csrf()}, body:JSON.stringify(body)});
      const response = await fetch(endpoint, config);
      const result = await response.json();
      if (!response.ok || !result.ok) throw Error(result.error || 'controller_unavailable');
      return result;
    }

    function post(type, data) {
      frame.contentWindow.postMessage({schema,type,...data}, '*');
    }

    function dispatch(command) {
      const target = connection.session_id;
      if (command.lab_id !== lab.slug || command.session_id !== target || !commandId.test(command.command_id)
          || !Object.hasOwn(connection.capabilities.commands, command.command)) throw Error('command_scope');
      if (state.revision !== command.expected_state_revision)
        return Promise.resolve({command_id:command.command_id, lab_id:lab.slug, session_id:target, status:'rejected'});
      return new Promise(resolve => {
        const finish = outcome => {
          clearTimeout(timer);
          pending = null;
          lifecycle.signal.removeEventListener('abort', abandoned);
          resolve(outcome);
        };
        const timeout = status => finish({command_id:command.command_id, lab_id:lab.slug, session_id:target,status});
        const abandoned = () => timeout('unknown');
        const timer = setTimeout(() => timeout('timed_out'), 3000);
        lifecycle.signal.addEventListener('abort', abandoned, {once:true});
        pending = {id:command.command_id, resolve:finish};
        post('lab:controller:command',{command});
      });
    }

    function receive(event) {
      if (event.source !== frame.contentWindow || event.origin !== 'null' || !connection) return;
      const data = event.data;
      if (!data || data.schema !== schema) return;
      if (data.type === 'lab:controller:state' && data.session_id === connection.session_id
          && Number.isSafeInteger(data.state?.revision) && data.state.revision >= (state?.revision || 0)) {
        state = data.state;
        send.disabled = busy;
        if (!busy) stateLabel.textContent = 'Map connected';
      }
      if (data.type === 'lab:controller:receipt' && pending && data.receipt?.command_id === pending.id
          && data.receipt.lab_id === lab.slug && data.receipt.session_id === connection.session_id) {
        const observation = data.receipt.observed_state;
        if (Number.isSafeInteger(observation?.revision) && observation.revision >= (state?.revision || 0))
          state = observation;
        pending.resolve(data.receipt);
      }
    }

    window.addEventListener('message', receive, {signal:lifecycle.signal});
    frame.addEventListener('load', async () => {
      if (connection) {
        lifecycle.abort(); // Changed iframe content cannot inherit the prior channel.
        send.disabled = true;
        stateLabel.textContent = 'The map reloaded. Reopen this Lab to reconnect Pulsar.';
        return;
      }
      try {
        connection = await request();
        for (const reference of connection.capabilities.sources || []) {
          const link = tag('a', '', reference.label);
          if (!['https://www.ninds.nih.gov', 'https://pubmed.ncbi.nlm.nih.gov'].includes(new URL(reference.url).origin)) continue;
          link.href = reference.url;
          link.target = '_blank';
          link.rel = 'noopener noreferrer';
          references.append(link);
        }
        post('lab:controller:bind', {lab_id:lab.slug, session_id:connection.session_id,
          simulator_version:connection.capabilities.simulator_version});
      } catch (error) {
        stateLabel.textContent = error.message === 'authentication_required'
          ? 'Sign in to staging to use Pulsar. Manual map controls are available.'
          : 'Pulsar could not connect. Manual map controls are available.';
      }
    }, {signal:lifecycle.signal});

    form.addEventListener('submit', async event => {
      event.preventDefault();
      const question = input.value.trim();
      if (!question || !state || busy || lifecycle.signal.aborted) return;
      const history = conversation.slice(-6);
      add('user', question);
      input.value = '';
      send.disabled = busy = true;
      stateLabel.textContent = 'Pulsar is working…';
      try {
        let response = await request({session_token:connection.session_token, state, question, history,
          locale:document.documentElement.lang || 'en'});
        for (let count = 0; response.status === 'accepted' && count < maxSteps; count++) {
          const receipt = await dispatch(response.command);
          if (lifecycle.signal.aborted) return;
          response = await request({observation_token:response.observation_token, receipt});
        }
        if (response.status === 'accepted' || !response.reply) throw Error('incomplete');
        add('pulsar', response.reply, response.provider);
      } catch (_) {
        if (!lifecycle.signal.aborted)
          add('pulsar', 'Pulsar could not confirm the requested result. Check the current map before trying again.', 'script');
      } finally {
        if (!lifecycle.signal.aborted) {
          busy = false;
          send.disabled = !state;
          stateLabel.textContent = 'Map connected';
        }
      }
    }, {signal:lifecycle.signal});
    return () => lifecycle.abort();
  }

  window.GraviLabController = {mount};
})();
