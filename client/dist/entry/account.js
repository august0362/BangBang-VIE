const form = document.getElementById('account-form');
const nav = document.getElementById('actions');
const status = document.getElementById('account-status');
const feedback = document.getElementById('feedback');
const submit = document.getElementById('submit-action');
const gameLink = document.getElementById('game-link');
function readFragment() {
  const params = new URLSearchParams(location.hash.slice(1));
  if (location.hash) history.replaceState(null, '', location.pathname + location.search);
  return params;
}
let fragment = readFragment();

let action = 'login';
let session = {};
let requireKey = false;
let passwordSignup = false;
let enabled = false;
const fields = {
  login: ['username', 'password'], register: ['username', 'displayName', 'email', 'password'],
  forgot: ['email'], resend: ['email'], verify: [], reset: ['password'],
  change: ['password'], link: ['email'], logout: [], 'recover-legacy': ['accessKey', 'password'],
};
const titles = {verify: 'Xác minh địa chỉ email', reset: 'Đặt lại mật khẩu', logout: 'Đăng xuất'};
const endpoint = endpointPath => new URL(`../../api/${endpointPath}`, import.meta.url);

const showMaintenance = () => location.replace(new URL('../offline.html', import.meta.url));

async function post(path, body = {}) {
  const response = await fetch(endpoint(path), {
    method: 'POST', cache: 'no-store', credentials: 'same-origin',
    headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body),
    signal: AbortSignal.timeout(15000),
  });
  return response.json();
}

const nameplate = document.getElementById('nameplate');
const preview = document.getElementById('preview-name');
const nickname = form.elements.displayName;
const buttons = {login: 'Vào game', register: 'Tạo tài khoản', logout: 'Xác nhận đăng xuất',
  verify: 'Xác nhận email', change: 'Lưu mật khẩu', reset: 'Lưu mật khẩu'};
function previewName() {
  const name = nickname.value.normalize('NFKC').trim().split(/\s+/u).join(' ');
  preview.textContent = name;
  nameplate.hidden = action !== 'register' || !name;
}
nickname.addEventListener('input', previewName);

const reveal = document.getElementById('reveal');
function revealPassword(visible) {
  form.elements.password.type = visible ? 'text' : 'password';
  reveal.setAttribute('aria-pressed', String(visible));
  reveal.setAttribute('aria-label', visible ? 'Ẩn mật khẩu' : 'Hiện mật khẩu');
}
reveal.addEventListener('click', () => revealPassword(form.elements.password.type === 'password'));

function choose(mode) {
  revealPassword(false);
  action = mode;
  form.reset();
  nav.dataset.mode = mode;
  previewName();
  feedback.textContent = '';
  form.hidden = false;
  const visible = new Set(fields[mode]);
  if (mode === 'register' && passwordSignup) visible.delete('email');
  if ((mode === 'login' || mode === 'register') && requireKey) visible.add('accessKey');
  if (mode === 'change' || mode === 'link') {
    visible.add(session.passwordRequired || !requireKey ? 'currentPassword' : 'accessKey');
  }
  for (const label of form.querySelectorAll('[data-field]')) {
    const field = label.dataset.field;
    const input = label.querySelector('input');
    label.hidden = !visible.has(field);
    input.disabled = label.hidden;
    input.required = !label.hidden && !(mode === 'login' && requireKey && ['username', 'password'].includes(field));
  }
  const password = form.elements.password;
  password.placeholder = mode === 'login' ? 'Nhập mật khẩu' : 'Ít nhất 12 ký tự';
  form.elements.username.placeholder = mode === 'register' ? 'Tên đăng nhập riêng, 3–32 ký tự' : 'Nhập tên tài khoản';
  form.elements.username.minLength = mode === 'register' ? 3 : 0;
  password.autocomplete = mode === 'login' ? 'current-password' : 'new-password';
  password.minLength = mode === 'login' ? 0 : 12;
  password.maxLength = mode === 'login' ? 256 : 128;
  document.getElementById('password-label').textContent = mode === 'login' ? 'Mật khẩu' : 'Mật khẩu mới';
  document.getElementById('access-key-label').textContent = mode === 'recover-legacy' ? 'Mã truy cập cũ' : 'Mã truy cập';
  for (const button of nav.querySelectorAll('button[data-action]')) button.setAttribute('aria-pressed', String(button.dataset.action === mode));
  document.getElementById('action-title').textContent = titles[mode] || nav.querySelector(`[data-action="${mode}"]`).textContent;
  document.getElementById('action-title').hidden = ['login', 'register'].includes(mode);
  submit.textContent = buttons[mode] || 'Tiếp tục';
}

async function refreshStatus() {
  session = await post('auth/status');
  gameLink.hidden = !session.success && !requireKey;
  nav.querySelector('[data-action="recover-legacy"]').hidden = requireKey || session.success;
  status.textContent = session.success ? (session.displayName || session.username) : '';
  if (session.success && !passwordSignup) {
    status.textContent += ` · ${session.verified ? 'Email đã xác minh' : session.email ? 'Email đang chờ xác minh' : 'Chưa liên kết email'}`;
  }
  for (const mode of ['change', 'link', 'logout']) {
    nav.querySelector(`[data-action="${mode}"]`).hidden = !session.success ||
      (mode === 'link' && (passwordSignup || session.verified));
  }
}

nav.addEventListener('click', event => {
  if (event.target.dataset.action && event.target.dataset.action !== action && !submit.disabled) choose(event.target.dataset.action);
});

window.addEventListener('hashchange', () => {
  fragment = readFragment();
  if (!enabled || passwordSignup) return;
  if (fragment.has('verify')) choose('verify');
  if (fragment.has('reset')) choose('reset');
});

form.addEventListener('submit', async event => {
  event.preventDefault();
  submit.disabled = true;
  const submitted = action;
  try {
    const data = Object.fromEntries(new FormData(form));
    if (submitted === 'register') data.displayName = data.displayName.normalize('NFKC').trim();
    if (submitted === 'reset' || submitted === 'verify') data.token = fragment.get(submitted) || '';
    const path = ['login', 'logout'].includes(submitted) ? submitted : `auth/${submitted}`;
    const result = await post(path, data);
    if (result.maintenance && !result.success) return showMaintenance();
    if (result.success && submitted === 'login') {
      location.assign(new URL('../#loading', import.meta.url));
      return;
    }
    if (result.success && (submitted === 'recover-legacy' || (submitted === 'register' && passwordSignup))) {
      choose('login');
      form.elements.username.value = result.username || data.username;
      form.elements.password.focus();
    } else if (result.success) {
      form.reset();
      previewName();
      if (['logout', 'change', 'verify', 'reset', 'link'].includes(submitted)) await refreshStatus();
      if (['logout', 'change'].includes(submitted)) choose('login');
    }
    feedback.dataset.error = String(!result.success);
    feedback.textContent = result.message || (result.success ? 'Đã thực hiện.' : 'Không thể thực hiện yêu cầu.');
  } catch {
    feedback.dataset.error = 'true';
    feedback.textContent = 'Không kết nối được. Vui lòng thử lại.';
  } finally {
    submit.disabled = false;
  }
});

try {
  const config = await fetch(endpoint('auth_config?build=account'), {cache: 'no-store'}).then(response => response.json());
  if (config.maintenance) {
    showMaintenance();
  } else if (!config.accountAuth) {
    document.getElementById('tabs').hidden = true;
    status.textContent = 'Tính năng tài khoản chưa khả dụng.';
  } else {
    requireKey = Boolean(config.requireAccessKey);
    passwordSignup = Boolean(config.passwordSignup);
    for (const mode of ['forgot', 'resend']) nav.querySelector(`[data-action="${mode}"]`).hidden = passwordSignup;
    enabled = true;
    await refreshStatus();
    const emailAction = !passwordSignup && (fragment.has('verify') ? 'verify' : fragment.has('reset') ? 'reset' : '');
    choose(emailAction || (session.success ? 'change' : 'login'));
    if (fragment.has('replaced') && !session.success) {
      feedback.dataset.error = 'true';
      feedback.textContent = 'Tài khoản vừa đăng nhập ở thiết bị khác.';
    }
  }
} catch {
  status.textContent = 'Không kết nối được với máy chủ.';
}
