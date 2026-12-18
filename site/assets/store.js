/* Private storage for PhD Radar: profile, tracker, contacts, saved items and settings.
 * Everything stays in this browser (IndexedDB, falling back to localStorage, then memory).
 * Optional: encrypted backup files and encrypted sync to a private GitHub repository you own.
 */
(function (root, factory) {
  const api = factory(root);
  if (typeof module === 'object' && module.exports) module.exports = api;
  else root.RadarStore = api;
})(typeof globalThis !== 'undefined' ? globalThis : this, function (root) {
  'use strict';
  const DB_NAME = 'phd-radar';
  const DB_VERSION = 1;
  const STORES = ['kv', 'tracker', 'contacts', 'saved', 'searches'];
  const LS = 'phd-radar:';
  let db = null;
  let mode = 'memory';
  const mem = {};
  STORES.forEach((s) => { mem[s] = new Map(); });

  function lsGet(store) { try { return JSON.parse(root.localStorage.getItem(LS + store) || '{}'); } catch (e) { return {}; } }
  function lsSet(store, obj) { try { root.localStorage.setItem(LS + store, JSON.stringify(obj)); return true; } catch (e) { return false; } }

  async function open() {
    try {
      if (!root.indexedDB) throw new Error('IndexedDB unavailable');
      db = await new Promise((resolve, reject) => {
        const req = root.indexedDB.open(DB_NAME, DB_VERSION);
        req.onupgradeneeded = () => { STORES.forEach((s) => { if (!req.result.objectStoreNames.contains(s)) req.result.createObjectStore(s, { keyPath: 'id' }); }); };
        req.onsuccess = () => resolve(req.result);
        req.onerror = () => reject(req.error);
        req.onblocked = () => reject(new Error('IndexedDB blocked'));
      });
      mode = 'indexeddb';
    } catch (e) {
      try { root.localStorage.setItem(LS + 'probe', '1'); root.localStorage.removeItem(LS + 'probe'); mode = 'localStorage'; } catch (e2) { mode = 'memory'; }
    }
    return mode;
  }
  function wrap(req) { return new Promise((res, rej) => { req.onsuccess = () => res(req.result); req.onerror = () => rej(req.error); }); }
  function os(store, write) { return db.transaction(store, write ? 'readwrite' : 'readonly').objectStore(store); }

  async function all(store) {
    if (mode === 'indexeddb') return wrap(os(store).getAll());
    if (mode === 'localStorage') return Object.values(lsGet(store));
    return Array.from(mem[store].values());
  }
  async function get(store, id) {
    if (mode === 'indexeddb') return wrap(os(store).get(id));
    if (mode === 'localStorage') return lsGet(store)[id] || undefined;
    return mem[store].get(id);
  }
  async function put(store, obj, opts) {
    const rec = Object.assign({}, obj);
    if (!(opts && opts.keepTimestamp && rec.updated_at)) rec.updated_at = new Date().toISOString();
    if (!rec.id) throw new Error('record needs an id');
    if (mode === 'indexeddb') await wrap(os(store, true).put(rec));
    else if (mode === 'localStorage') { const m = lsGet(store); m[rec.id] = rec; lsSet(store, m); }
    else mem[store].set(rec.id, rec);
    return rec;
  }
  async function del(store, id) {
    if (mode === 'indexeddb') return wrap(os(store, true).delete(id));
    if (mode === 'localStorage') { const m = lsGet(store); delete m[id]; lsSet(store, m); return; }
    mem[store].delete(id);
  }
  async function clear(store) {
    if (mode === 'indexeddb') return wrap(os(store, true).clear());
    if (mode === 'localStorage') { lsSet(store, {}); return; }
    mem[store].clear();
  }
  async function getValue(key, fallback) { const r = await get('kv', key); return r ? r.value : fallback; }
  async function setValue(key, value) { return put('kv', { id: key, value }); }

  async function exportAll() {
    const data = {};
    for (const s of STORES) data[s] = await all(s);
    return { schema: 'phd-radar-backup/1', exported_at: new Date().toISOString(), data };
  }
  async function importAll(doc) {
    if (!doc || !doc.data) throw new Error('This file is not a PhD Radar backup.');
    const counts = {};
    for (const s of STORES) {
      counts[s] = 0;
      for (const rec of doc.data[s] || []) {
        if (!rec || !rec.id) continue;
        const existing = await get(s, rec.id);
        if (!existing || !existing.updated_at || (rec.updated_at || '') >= existing.updated_at) {
          await put(s, rec, { keepTimestamp: true });
          counts[s] += 1;
        }
      }
    }
    return counts;
  }
  async function importSeed(seed) {
    if (!seed || !/^phd-radar-(private-seed|profile|private-import)/.test(seed.schema || '')) throw new Error('This file is not a PhD Radar private file.');
    const counts = { profile: 0, contacts: 0, tracker: 0, settings: 0 };
    const profile = seed.schema.startsWith('phd-radar-profile') ? seed : seed.profile;
    if (profile) { await setValue('profile', profile); counts.profile = 1; }
    for (const c of seed.contacts || seed.relationships || []) {
      const id = c.id || ('c-' + String(c.name || c.legacy_id || Math.random()).toLowerCase().replace(/[^a-z0-9]+/g, '-'));
      const existing = await get('contacts', id);
      if (!existing) { await put('contacts', Object.assign({ id }, c)); counts.contacts += 1; }
    }
    for (const t of seed.tracker || []) {
      const existing = await get('tracker', t.id);
      if (!existing) { await put('tracker', Object.assign({ checklist: [], references: [], deadlines: [] }, t)); counts.tracker += 1; }
    }
    if (seed.settings) { await setValue('settings', Object.assign({}, await getValue('settings', {}), seed.settings)); counts.settings = 1; }
    for (const r of seed.reminders || []) {
      const id = 'rem-' + (r.legacy_id || Math.random().toString(36).slice(2));
      if (!(await get('tracker', id))) { await put('tracker', { id, title: r.title || r.text || 'Reminder', stage: 'Saved', notes: r.notes || r.text || '', deadlines: r.date ? [{ label: 'Reminder', date: r.date }] : [] }); counts.tracker += 1; }
    }
    return counts;
  }

  // --- encryption (AES-GCM with a PBKDF2-derived key) ---------------------------------
  function bytesToB64(bytes) {
    let bin = '';
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + chunk));
    return root.btoa(bin);
  }
  function b64ToBytes(s) { const bin = root.atob(s); const out = new Uint8Array(bin.length); for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i); return out; }
  async function deriveKey(passphrase, salt) {
    const base = await root.crypto.subtle.importKey('raw', new TextEncoder().encode(passphrase), 'PBKDF2', false, ['deriveKey']);
    return root.crypto.subtle.deriveKey({ name: 'PBKDF2', salt, iterations: 250000, hash: 'SHA-256' }, base, { name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
  }
  async function encrypt(obj, passphrase) {
    if (!passphrase || passphrase.length < 8) throw new Error('Use a passphrase of at least 8 characters.');
    const salt = root.crypto.getRandomValues(new Uint8Array(16));
    const iv = root.crypto.getRandomValues(new Uint8Array(12));
    const key = await deriveKey(passphrase, salt);
    const ct = await root.crypto.subtle.encrypt({ name: 'AES-GCM', iv }, key, new TextEncoder().encode(JSON.stringify(obj)));
    return { schema: 'phd-radar-backup-encrypted/1', kdf: 'PBKDF2-SHA256-250000', cipher: 'AES-GCM-256', salt: bytesToB64(salt), iv: bytesToB64(iv), ct: bytesToB64(new Uint8Array(ct)) };
  }
  async function decrypt(doc, passphrase) {
    if (!doc || doc.schema !== 'phd-radar-backup-encrypted/1') throw new Error('This is not an encrypted PhD Radar backup.');
    const key = await deriveKey(passphrase, b64ToBytes(doc.salt));
    let plain;
    try { plain = await root.crypto.subtle.decrypt({ name: 'AES-GCM', iv: b64ToBytes(doc.iv) }, key, b64ToBytes(doc.ct)); }
    catch (e) { throw new Error('Wrong passphrase, or the file is damaged.'); }
    return JSON.parse(new TextDecoder().decode(plain));
  }

  // --- optional sync to a private GitHub repository ------------------------------------
  function utf8ToB64(s) { return bytesToB64(new TextEncoder().encode(s)); }
  function b64ToUtf8(s) { return new TextDecoder().decode(b64ToBytes(s.replace(/\s/g, ''))); }
  async function gh(cfg, method, body) {
    const url = 'https://api.github.com/repos/' + cfg.repo + '/contents/' + encodeURIComponent(cfg.path || 'phd-radar-backup.json');
    const res = await root.fetch(url + (method === 'GET' ? '?ref=' + encodeURIComponent(cfg.branch || 'main') : ''), {
      method, headers: { Authorization: 'Bearer ' + cfg.token, Accept: 'application/vnd.github+json', 'Content-Type': 'application/json' },
      body: body ? JSON.stringify(body) : undefined
    });
    if (res.status === 404 && method === 'GET') return null;
    if (!res.ok) throw new Error('GitHub answered ' + res.status + '. Check the token, repository name and permissions.');
    return res.json();
  }
  async function githubPush(cfg) {
    const enc = await encrypt(await exportAll(), cfg.passphrase);
    const existing = await gh(cfg, 'GET');
    await gh(cfg, 'PUT', { message: 'PhD Radar encrypted backup', content: utf8ToB64(JSON.stringify(enc)), branch: cfg.branch || 'main', sha: existing ? existing.sha : undefined });
    return { pushed: true, at: new Date().toISOString() };
  }
  async function githubPull(cfg) {
    const file = await gh(cfg, 'GET');
    if (!file) throw new Error('No backup found in that repository yet. Push first.');
    const doc = await decrypt(JSON.parse(b64ToUtf8(file.content)), cfg.passphrase);
    return importAll(doc);
  }

  return {
    open, all, get, put, del, clear, getValue, setValue, exportAll, importAll, importSeed, encrypt, decrypt, githubPush, githubPull,
    STORES, get mode() { return mode; }
  };
});
