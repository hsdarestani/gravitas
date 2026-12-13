(() => {
  const page = document.documentElement;
  const monthly = document.querySelector('#monthly');
  const once = document.querySelector('#once');
  const custom = document.querySelector('#custom');
  const submit = document.querySelector('#submit');
  const checkout = document.querySelector('#checkout');
  const theme = document.querySelector('#theme');
  const presets = [...document.querySelectorAll('.amount')];
  const values = document.querySelectorAll('[data-support-value]');
  const currency = new Intl.NumberFormat('en-IE', {
    style: 'currency', currency: 'EUR', maximumFractionDigits: 2, minimumFractionDigits: 0,
  });
  const defaultPreset = presets.find(button => button.getAttribute('aria-pressed') === 'true');
  let preset = defaultPreset;
  let recurring = true;

  function render() {
    const amount = preset ? Number(preset.dataset.amount) : custom.valueAsNumber;
    const valid = Number.isFinite(amount) && (preset !== null || custom.validity.valid);
    page.dataset.supportFrequency = recurring ? 'monthly' : 'once';
    page.dataset.supportAmountState = valid ? 'valid' : 'invalid';
    monthly.setAttribute('aria-pressed', String(recurring));
    once.setAttribute('aria-pressed', String(!recurring));
    custom.setAttribute('aria-invalid', String(!valid));
    presets.forEach(button => button.setAttribute('aria-pressed', String(button === preset)));
    submit.disabled = !valid;
    if (valid) values.forEach(node => { node.textContent = currency.format(amount); });
  }

  presets.forEach(button => button.addEventListener('click', () => {
    custom.value = '';
    preset = button;
    render();
  }));
  custom.addEventListener('input', () => {
    recurring = false;
    preset = null;
    render();
  });
  monthly.addEventListener('click', () => {
    recurring = true;
    if (!preset) {
      custom.value = '';
      preset = defaultPreset;
    }
    render();
  });
  once.addEventListener('click', () => {
    recurring = false;
    render();
  });
  submit.addEventListener('click', () => checkout.showModal());
  document.querySelector('#close').addEventListener('click', () => checkout.close());
  theme.addEventListener('click', () => {
    page.dataset.theme = page.dataset.theme === 'dark' ? 'light' : 'dark';
  });
  render();
})();
