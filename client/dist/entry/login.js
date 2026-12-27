const shell = document.getElementById('m8-shell');
const hero = document.getElementById('vie-entry-hero');
let status;
let error;

function syncEntry() {
  const stage = shell.querySelector('.m8-stage');
  if (!stage) return;
  status ??= stage.querySelector('.m8-status');
  error ??= stage.querySelector('.m8-error');

  if (shell.dataset.screen !== 'login') {
    for (const message of [status, error]) {
      if (message && message.parentElement !== stage) stage.append(message);
    }
    return;
  }

  const form = stage.querySelector('.m8-login');
  const key = form?.querySelector('[data-testid="m8-access-key"]');
  if (key) key.placeholder = 'Mã do quản trị cấp';
  if (!form || form.previousElementSibling?.classList.contains('vie-entry-hero')) return;
  // The existing client builds the two lobby art layers before the login form.
  while (form.previousElementSibling) form.previousElementSibling.remove();
  form.before(hero.content.cloneNode(true));
  form.querySelector('h1').replaceChildren(document.createElement('vie-realm-mark'));
  for (const message of [status, error]) {
    if (message) form.append(message);
  }
}

new MutationObserver(syncEntry).observe(shell, { attributes: true, attributeFilter: ['data-screen'] });
syncEntry();

// A failed session check must never leave the initial navigation on a frozen 0%.
if (location.hash === '#loading') {
  setTimeout(() => {
    if (location.hash === '#loading' && !shell.dataset.assetLoading) {
      document.getElementById("loading").hidden = true;
      history.replaceState(history.state, '', location.pathname + location.search);
    }
  }, 15000);
}
