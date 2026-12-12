const shell = document.getElementById('m8-shell');
const accountUrl = new URL('../account.html', import.meta.url);
const configUrl = new URL('../../api/auth_config', import.meta.url);

fetch(configUrl, {cache: 'no-store'}).then(response => response.json()).then(config => {
  if (!config.accountAuth || !shell) return;
  const link = document.createElement('a');
  link.href = accountUrl;
  link.textContent = 'Tài khoản và mật khẩu';
  link.className = 'vie-account-entry';
  link.style.cssText = 'position:fixed;right:12px;bottom:12px;z-index:25;padding:8px 12px;' +
    'font:600 14px system-ui,sans-serif;background:#212c3a;color:#f6e6bb;border:1px solid #65728a;' +
    'border-radius:5px;text-decoration:none';
  document.body.append(link);
  const sync = () => {
    link.hidden = !['login', 'lobby', 'hall'].includes(shell.dataset.screen);
  };
  new MutationObserver(sync).observe(shell, {attributes: true, attributeFilter: ['data-screen']});
  sync();
}).catch(() => {});
