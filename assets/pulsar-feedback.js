const issues = {
  inaccurate: 'Inaccurate answer',
  incomplete: 'Incomplete answer',
  irrelevant: 'Did not answer the question',
  sources: 'Missing or incorrect sources',
  other: 'Other',
};

export function attachPulsarFeedback(container, receipt, {initial = '', onChange = () => {}, buttonClass = '', endpoint = '/api/pulsar/feedback/'} = {}) {
  if (!receipt || typeof receipt.token !== 'string') return;
  const node = (tag, text = '') => {
    const element = document.createElement(tag);
    element.textContent = text;
    return element;
  };
  const button = (text, run) => {
    const control = node('button', text);
    control.type = 'button';
    control.className = buttonClass;
    control.addEventListener('click', run);
    return control;
  };
  const controls = node('div');
  controls.setAttribute('role', 'group');
  controls.setAttribute('aria-label', 'Rate this Pulsar response');
  controls.className = 'gchat__links';
  const status = node('small');
  status.setAttribute('role', 'status');
  const details = node('div');
  details.hidden = true;
  const category = node('select');
  category.setAttribute('aria-label', 'Problem with this response (optional)');
  const placeholder = node('option', 'Select a problem (optional)');
  placeholder.value = '';
  category.append(placeholder);
  for (const [id, label] of Object.entries(issues)) {
    const option = node('option', label);
    option.value = id;
    category.append(option);
  }
  const reason = node('textarea');
  reason.maxLength = 400;
  reason.rows = 2;
  reason.placeholder = 'Short explanation (optional)';
  reason.setAttribute('aria-label', reason.placeholder);
  const warning = node('small', 'Please leave out personal or confidential details.');
  let rating = initial;
  let pending = false;
  const like = button('Like', () => submit('rate', {rating:'like'}));
  const dislike = button('Dislike', async () => {
    if (rating === 'dislike') {
      const current = await submit('read');
      if (!current) return;
      category.value = current.feedback?.issue || '';
      reason.value = current.feedback?.reason || '';
    }
    details.hidden = false;
    category.focus();
  });
  const remove = button('Remove rating', () => submit('remove'));
  const save = button('Save dislike', () => submit('rate', {rating:'dislike', issue:category.value, reason:reason.value}));
  const cancel = button('Cancel', () => { details.hidden = true; dislike.focus(); });
  details.append(category, reason, warning, save, cancel);
  controls.append(like, dislike, remove, status);
  container.append(controls, details);

  function sync() {
    like.setAttribute('aria-pressed', String(rating === 'like'));
    dislike.setAttribute('aria-pressed', String(rating === 'dislike'));
    remove.hidden = !rating;
    for (const control of [like, dislike, remove, save, cancel, category, reason]) control.disabled = pending;
  }
  async function submit(action, fields = {}) {
    if (pending) return null;
    pending = true;
    sync();
    status.textContent = action === 'read' ? 'Loading feedback…' : 'Saving feedback…';
    try {
      const response = await fetch(endpoint, {
        method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json'},
        body:JSON.stringify({token:receipt.token, action, ...fields}), signal:AbortSignal.timeout(10000),
      });
      if (response.status === 410) {
        status.textContent = 'The feedback window for this response has closed.';
        return null;
      }
      if (!response.ok) throw new Error('feedback_unavailable');
      const data = await response.json();
      if (!data.ok) throw new Error('feedback_unavailable');
      rating = data.feedback?.rating || '';
      onChange(rating);
      if (action !== 'read') {
        details.hidden = true;
        category.value = '';
        reason.value = '';
      }
      status.textContent = action === 'read' ? '' : rating ? 'Feedback saved.' : 'Rating removed.';
      return data;
    } catch {
      status.textContent = 'Feedback could not be confirmed. Try again.';
      return null;
    } finally {
      pending = false;
      sync();
    }
  }
  sync();
}
