const BASE_PATH = window.location.pathname.replace(/\/+$/, '');

// GSM Modem Gateway – Frontend JS

let ws = null;
let contacts = [];
let currentSmsTab = 'inbox';

// ── Init ──────────────────────────────────────────────────────────────────────
document.addEventListener('DOMContentLoaded', () => {
  connectWS();
  loadInbox();
  loadContacts();
  loadSettings();

  // SMS char counter
  const txt = document.getElementById('sms-text');
  if (txt) txt.addEventListener('input', () => {
    document.getElementById('sms-chars').textContent = 160 - txt.value.length;
  });
});

// ── WebSocket ─────────────────────────────────────────────────────────────────
function connectWS() {
  const base = window.location.pathname.replace(/\/+$/, "");
  const proto = location.protocol === "https:" ? "wss" : "ws";
  ws = new WebSocket(`${proto}://${location.host}${base}/ws`);
  ws.onmessage = (e) => {
    const msg = JSON.parse(e.data);
    if (msg.type === 'status') updateStatus(msg.data);
    if (msg.type === 'sms') {
      showToast(`📩 SMS von ${msg.data.sender}`);
      if (currentSmsTab === 'inbox') loadInbox();
      loadRecentSms();
      updateUnreadBadge();
    }
  };
  ws.onclose = () => setTimeout(connectWS, 3000);
  ws.onerror = () => ws.close();
}

// ── Status ────────────────────────────────────────────────────────────────────
function updateStatus(s) {
  const badge = document.getElementById('modem-badge');
  badge.textContent = s.connected ? 'Online' : 'Offline';
  badge.className = 'badge ' + (s.connected ? 'badge-online' : 'badge-offline');

  setText('stat-connected', s.connected ? '✅ Verbunden' : '❌ Getrennt');
  setText('stat-network', s.network || '–');
  setText('stat-sim', s.sim_imsi ? `***${s.sim_imsi.slice(-4)}` : '–');
  setText('stat-model', s.model ? `${s.model} ${s.revision || ''}`.trim() : '–');

  const pct = s.signal_percent || 0;
  const bar = document.getElementById('signal-bar');
  if (bar) {
    bar.style.width = pct + '%';
    bar.style.background = pct < 20 ? '#ff453a' : pct < 60 ? '#ffd60a' : '#30d158';
  }
  setText('signal-pct', `${pct}% (${s.signal_raw}/31)`);
}

// ── Tabs ──────────────────────────────────────────────────────────────────────
function showTab(name) {
  document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(el => el.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  event.currentTarget.classList.add('active');
  if (name === 'sms') { loadInbox(); loadOutbox(); }
  if (name === 'contacts') loadContacts();
  if (name === 'dashboard') loadRecentSms();
}

function showSmsTab(tab, btn) {
  currentSmsTab = tab;
  document.querySelectorAll('.tab-small').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  document.getElementById('sms-inbox-list').style.display = tab === 'inbox' ? '' : 'none';
  document.getElementById('sms-outbox-list').style.display = tab === 'outbox' ? '' : 'none';
}

// ── SMS Inbox ─────────────────────────────────────────────────────────────────
async function loadInbox() {
  const res = await api('/api/sms/inbox');
  if (!res) return;
  updateUnreadBadge(res.unread);
  renderSmsInbox(res.messages, 'sms-inbox-list');
}

async function loadRecentSms() {
  const res = await api('/api/sms/inbox?limit=5');
  if (!res) return;
  renderSmsInbox(res.messages, 'recent-sms', true);
}

function renderSmsInbox(msgs, containerId, compact = false) {
  const el = document.getElementById(containerId);
  if (!el) return;
  if (!msgs.length) { el.innerHTML = '<p style="color:var(--text2);font-size:.85rem;padding:.5rem 0">Keine Nachrichten</p>'; return; }
  el.innerHTML = msgs.map(m => `
    <div class="sms-item ${m.read ? '' : 'unread'}" id="sms-${m.id}">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <span class="sms-sender">${esc(m.sender_name || m.sender)}</span>
        <span class="sms-time">${formatTime(m.received_at || m.timestamp)}</span>
      </div>
      <div class="sms-body">${esc(m.message)}</div>
      ${!compact ? `<div class="sms-actions">
        ${!m.read ? `<button class="btn btn-sm btn-secondary" onclick="markRead(${m.id})">Gelesen</button>` : ''}
        <button class="btn btn-sm btn-secondary" onclick="replyTo('${esc(m.sender)}')">Antworten</button>
        <button class="btn btn-sm btn-danger" onclick="deleteSms(${m.id})">Löschen</button>
      </div>` : ''}
    </div>`).join('');
}

async function loadOutbox() {
  const res = await api('/api/sms/outbox');
  if (!res) return;
  const el = document.getElementById('sms-outbox-list');
  if (!el) return;
  if (!res.messages.length) { el.innerHTML = '<p style="color:var(--text2);font-size:.85rem;padding:.5rem 0">Keine gesendeten Nachrichten</p>'; return; }
  el.innerHTML = res.messages.map(m => `
    <div class="sms-item">
      <div style="display:flex;justify-content:space-between;align-items:center">
        <span class="sms-sender">→ ${esc(m.recipient_name || m.recipient)}</span>
        <span class="sms-time">${formatTime(m.timestamp)}</span>
      </div>
      <div class="sms-body">${esc(m.message)}</div>
    </div>`).join('');
}

async function markRead(id) {
  await api(`/api/sms/${id}/read`, 'POST');
  const el = document.getElementById(`sms-${id}`);
  if (el) el.classList.remove('unread');
  updateUnreadBadge();
}

async function deleteSms(id) {
  if (!confirm('SMS löschen?')) return;
  await api(`/api/sms/${id}`, 'DELETE');
  loadInbox();
}

function replyTo(number) {
  document.getElementById('sms-to').value = number;
  showTabByName('sms');
  document.getElementById('sms-text').focus();
}

function showTabByName(name) {
  document.querySelectorAll('.tab-content').forEach(el => el.classList.remove('active'));
  document.querySelectorAll('.tab').forEach(el => el.classList.remove('active'));
  document.getElementById('tab-' + name).classList.add('active');
  document.querySelectorAll('.tab').forEach(el => { if (el.textContent.toLowerCase().includes(name.substring(0,3))) el.classList.add('active'); });
}

// ── Send SMS ──────────────────────────────────────────────────────────────────
async function sendSms() {
  const to = document.getElementById('sms-to').value.trim();
  const text = document.getElementById('sms-text').value.trim();
  const statusEl = document.getElementById('sms-status');
  if (!to || !text) { setStatus(statusEl, 'Nummer und Nachricht erforderlich.', 'err'); return; }

  // Resolve contact name to number
  const contact = contacts.find(c => c.name.toLowerCase() === to.toLowerCase());
  const number = contact ? contact.number : to;

  setStatus(statusEl, 'Sende…', '');
  const res = await api('/api/sms/send', 'POST', { number, message: text });
  if (res && res.success) {
    setStatus(statusEl, '✅ Gesendet!', 'ok');
    document.getElementById('sms-text').value = '';
    document.getElementById('sms-chars').textContent = '160';
    loadOutbox();
  } else {
    setStatus(statusEl, '❌ Senden fehlgeschlagen.', 'err');
  }
}

// ── Contacts ──────────────────────────────────────────────────────────────────
async function loadContacts() {
  const res = await api('/api/contacts');
  if (!res) return;
  contacts = res.contacts;
  renderContacts();
  updateContactDatalist();
}

function renderContacts() {
  const el = document.getElementById('contacts-list');
  if (!el) return;
  if (!contacts.length) { el.innerHTML = '<p style="color:var(--text2);font-size:.85rem;padding:.5rem 0">Keine Kontakte</p>'; return; }
  el.innerHTML = contacts.map(c => `
    <div class="contact-item">
      <div class="contact-info">
        <div class="contact-name">${esc(c.name)}</div>
        <div class="contact-number">${esc(c.number)}</div>
        ${c.notes ? `<div style="font-size:.78rem;color:var(--text2)">${esc(c.notes)}</div>` : ''}
      </div>
      <div class="contact-actions">
        <button class="btn btn-sm btn-secondary" onclick="openContactModal(${c.id})">✏️</button>
        <button class="btn btn-sm btn-danger" onclick="deleteContact(${c.id})">🗑️</button>
      </div>
    </div>`).join('');
}

function updateContactDatalist() {
  const dl = document.getElementById('contact-list');
  if (!dl) return;
  dl.innerHTML = contacts.map(c => `<option value="${esc(c.number)}">${esc(c.name)}</option>`).join('');
}

function openContactModal(id = null) {
  document.getElementById('modal-title').textContent = id ? 'Kontakt bearbeiten' : 'Kontakt erstellen';
  document.getElementById('modal-contact-id').value = id || '';
  if (id) {
    const c = contacts.find(x => x.id === id);
    if (c) {
      document.getElementById('modal-name').value = c.name;
      document.getElementById('modal-number').value = c.number;
      document.getElementById('modal-notes').value = c.notes || '';
    }
  } else {
    document.getElementById('modal-name').value = '';
    document.getElementById('modal-number').value = '';
    document.getElementById('modal-notes').value = '';
  }
  document.getElementById('contact-modal').style.display = 'flex';
}

function closeContactModal() {
  document.getElementById('contact-modal').style.display = 'none';
}

async function saveContact() {
  const id = document.getElementById('modal-contact-id').value;
  const data = {
    name: document.getElementById('modal-name').value.trim(),
    number: document.getElementById('modal-number').value.trim(),
    notes: document.getElementById('modal-notes').value.trim(),
  };
  if (!data.name || !data.number) return;
  if (id) {
    await api(`/api/contacts/${id}`, 'PUT', data);
  } else {
    await api('/api/contacts', 'POST', data);
  }
  closeContactModal();
  loadContacts();
}

async function deleteContact(id) {
  if (!confirm('Kontakt löschen?')) return;
  await api(`/api/contacts/${id}`, 'DELETE');
  loadContacts();
}

// ── Settings ──────────────────────────────────────────────────────────────────
async function loadSettings() {
  const s = await api('/api/settings');
  if (!s) return;
  setValue('set-serial', s.serial_port);
  setValue('set-baud', s.baud_rate);
  setChecked('set-ai-auto', s.ai_auto_reply === 'true' || s.ai_enabled === 'true');
  setValue('set-anthropic-key', s.anthropic_api_key || '');
  setValue('set-system-prompt', s.ai_system_prompt || '');
  setValue('set-whitelist', s.ai_whitelist || '');
  setValue('set-blacklist', s.ai_blacklist || '');
  setChecked('set-mqtt', s.mqtt_enabled === 'true');
  setValue('set-mqtt-host', s.mqtt_host);
  setValue('set-mqtt-port', s.mqtt_port);
  setValue('set-mqtt-user', s.mqtt_username || '');
}

async function saveSettings() {
  const statusEl = document.getElementById('settings-status');
  const settings = {
    serial_port: document.getElementById('set-serial').value,
    baud_rate: document.getElementById('set-baud').value,
    ai_enabled: document.getElementById('set-ai-auto').checked.toString(),
    anthropic_api_key: document.getElementById('set-anthropic-key').value,
    ai_system_prompt: document.getElementById('set-system-prompt').value,
    ai_whitelist: document.getElementById('set-whitelist').value,
    ai_blacklist: document.getElementById('set-blacklist').value,
    ai_auto_reply: document.getElementById('set-ai-auto').checked.toString(),
    mqtt_enabled: document.getElementById('set-mqtt').checked.toString(),
    mqtt_host: document.getElementById('set-mqtt-host').value,
    mqtt_port: document.getElementById('set-mqtt-port').value,
    mqtt_username: document.getElementById('set-mqtt-user').value,
    mqtt_password: document.getElementById('set-mqtt-pass').value,
  };
  const res = await api('/api/settings', 'POST', { settings });
  setStatus(statusEl, res && res.success ? '✅ Gespeichert!' : '❌ Fehler', res && res.success ? 'ok' : 'err');
}

async function sendAt() {
  const cmd = document.getElementById('at-cmd').value.trim();
  if (!cmd) return;
  const res = await api('/api/at', 'POST', { cmd });
  document.getElementById('at-response').textContent = res ? res.response : 'Fehler';
}

// ── Helpers ───────────────────────────────────────────────────────────────────
async function api(path, method = 'GET', body = null) {
  try {
    const opts = { method, headers: { 'Content-Type': 'application/json' } };
    if (body) opts.body = JSON.stringify(body);
    const res = await fetch(BASE_PATH + path, opts);
    if (!res.ok) return null;
    return await res.json();
  } catch (e) {
    console.error('API error:', e);
    return null;
  }
}

function esc(s) {
  return String(s || '').replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;');
}

function setText(id, val) { const el = document.getElementById(id); if (el) el.textContent = val; }
function setValue(id, val) { const el = document.getElementById(id); if (el) el.value = val; }
function setChecked(id, val) { const el = document.getElementById(id); if (el) el.checked = val; }

function setStatus(el, msg, type) {
  if (!el) return;
  el.textContent = msg;
  el.className = 'status-msg ' + (type || '');
  if (type === 'ok') setTimeout(() => { el.textContent = ''; }, 3000);
}

function formatTime(ts) {
  if (!ts) return '';
  try { return new Date(ts).toLocaleString('de-DE', { day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit' }); }
  catch { return ts; }
}

function updateUnreadBadge(count) {
  const badge = document.getElementById('unread-badge');
  if (!badge) return;
  if (count === undefined) {
    api('/api/sms/inbox').then(r => { if (r) updateUnreadBadge(r.unread); });
    return;
  }
  badge.textContent = `${count} neu`;
  badge.style.display = count > 0 ? '' : 'none';
}

function showToast(msg) {
  const t = document.createElement('div');
  t.style.cssText = 'position:fixed;bottom:1.5rem;left:50%;transform:translateX(-50%);background:#2c2c2e;color:#f2f2f7;padding:.7rem 1.5rem;border-radius:999px;font-size:.9rem;box-shadow:0 4px 20px rgba(0,0,0,.4);z-index:9999;transition:opacity .3s';
  t.textContent = msg;
  document.body.appendChild(t);
  setTimeout(() => { t.style.opacity = '0'; setTimeout(() => t.remove(), 300); }, 3000);
}
