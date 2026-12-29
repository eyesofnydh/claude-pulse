"use strict";
// =============================================================================
// Watchwick — phone view
// -----------------------------------------------------------------------------
// Opt-in (`node server/serve.js --phone`): the dashboard is also served on this
// computer's home-network address, read-only, to devices that were paired.
//
// Pairing: a link with a random one-time code (shown as a QR code) that works once,
// for 10 minutes, or the 6-digit code shown with it, typed on the phone (an iPhone
// home-screen app keeps its own cookies, so it pairs itself this way). Ten wrong
// codes in 10 minutes cancel every open code. Opening it gives the phone a device key in a cookie; only a hash
// of that key is stored, in ~/.claude/pulse/phone.json. "Forget paired phones"
// (or deleting that file) signs every phone out.
//
// Phones get less than the computer: no first prompts or task labels (which name
// files and commands), just state, project folder name, timing and token counts.
// =============================================================================
const fs = require("node:fs");
const os = require("node:os");
const path = require("node:path");
const crypto = require("node:crypto");
const core = require("../core/state");

const FILE = path.join(core.ROOT, "phone.json");
const COOKIE = "watchwick_phone";
const PAIR_TTL_MS = 10 * 60 * 1000;
const MAX_DEVICES = 8;
const DEVICE_DAYS = 180;
const MAX_WRONG = 10;

const hash = s => crypto.createHash("sha256").update(String(s)).digest("hex");
const same = (a, b) => a.length === b.length && crypto.timingSafeEqual(Buffer.from(a), Buffer.from(b));
const token = (bytes = 24) => crypto.randomBytes(bytes).toString("base64url");

// Home-network IPv4 addresses, best first. Virtual adapters (WSL, Hyper-V, VPN-ish
// VM bridges) are skipped; a Tailscale address (100.64/10) is kept, last.
function addresses(ifaces = os.networkInterfaces()) {
  const out = [];
  for (const [name, list] of Object.entries(ifaces)) {
    if (/vEthernet|WSL|VirtualBox|VMware|Hyper-V|Docker|Loopback|vboxnet|veth|br-|docker/i.test(name)) continue;
    for (const a of list || []) {
      const v4 = a.family === "IPv4" || a.family === 4;
      if (!v4 || a.internal || a.address.startsWith("169.254.")) continue;
      const [p, q] = a.address.split(".").map(Number);
      const rank = p === 192 && q === 168 ? 0 : p === 10 ? 1 : p === 172 && q >= 16 && q < 32 ? 2
        : p === 100 && q >= 64 && q < 128 ? 3 : -1;
      if (rank >= 0) out.push({ address: a.address, name, rank });
    }
  }
  return out.sort((a, b) => a.rank - b.rank).map(a => a.address);
}

// A private, home-network IPv4 the phone view is allowed to bind to: RFC-1918 (192.168/16,
// 10/8, 172.16-31/12), plus Tailscale/CGNAT (100.64/10, an authenticated tailnet). Anything
// else is a public address, and serving the dashboard there would expose it to the internet,
// so --host refuses it (see serve.js). addresses() already auto-picks only these ranges.
function isLanAddress(addr) {
  const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})$/.exec(String(addr || ""));
  if (!m || m.slice(1).some(n => Number(n) > 255)) return false;
  const p = Number(m[1]), q = Number(m[2]);
  return (p === 192 && q === 168) || p === 10 || (p === 172 && q >= 16 && q < 32)
    || (p === 100 && q >= 64 && q < 128);
}

const isLoopback = addr => ["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(addr);

function cookies(header = "") {
  const out = {};
  for (const part of String(header).split(";")) {
    const i = part.indexOf("=");
    if (i > 0) out[part.slice(0, i).trim()] = part.slice(i + 1).trim();
  }
  return out;
}

class Phone {
  constructor({ file = FILE, host = "", port = 7878, now = Date.now } = {}) {
    this.file = file;
    this.host = host;
    this.port = port;
    this.now = now;
    this.pending = [];             // [{hash, short, expires}] one-time pairing codes (link, 6 digits)
    this.wrong = [];               // times of wrong 6-digit codes
    this.devices = [];             // [{id, hash, added, seen}]
    this.mtime = -1;
    this.read();
  }

  read() {
    try {
      const st = fs.statSync(this.file);
      if (st.mtimeMs === this.mtime) return;
      this.mtime = st.mtimeMs;
      const d = JSON.parse(fs.readFileSync(this.file, "utf8"));
      this.devices = (Array.isArray(d.devices) ? d.devices : [])
        .filter(x => x && typeof x.hash === "string" && /^[0-9a-f]{64}$/.test(x.hash));
    } catch { this.devices = []; this.mtime = -1; }
  }

  save() {
    fs.mkdirSync(path.dirname(this.file), { recursive: true, mode: 0o700 });
    const tmp = this.file + "." + process.pid + ".tmp";
    fs.writeFileSync(tmp, JSON.stringify({ devices: this.devices }, null, 1), { mode: 0o600 });
    fs.renameSync(tmp, this.file);
    try { this.mtime = fs.statSync(this.file).mtimeMs; } catch {}
  }

  url(pathname = "/") { return `http://${this.host}:${this.port}${pathname}`; }

  // A new pairing link. Older unused links stay valid until they expire (at most 3).
  pair() {
    const code = token(18), expires = this.now() + PAIR_TTL_MS;
    this.pending = this.pending.filter(p => p.expires > this.now()).slice(-2);
    let short;
    do short = String(crypto.randomInt(0, 1e6)).padStart(6, "0");
    while (this.pending.some(p => same(p.short, hash(short))));
    this.pending.push({ hash: hash(code), short: hash(short), expires });
    return { url: this.url("/pair?k=" + code), code: short, expires };
  }

  // Use a pairing code (the link's, or the 6 digits): returns the device key to set as
  // a cookie, or null.
  redeem(code) {
    if (typeof code !== "string") return null;
    code = code.replace(/\s+/g, "");
    const digits = /^\d{6}$/.test(code);
    if (!digits && !/^[\w-]{16,64}$/.test(code)) return null;
    const h = hash(code), t = this.now();
    if (digits) {
      this.wrong = this.wrong.filter(w => t - w < PAIR_TTL_MS);
      if (this.wrong.length >= MAX_WRONG) return null;
    }
    const at = this.pending.findIndex(p => p.expires > t && same(digits ? p.short : p.hash, h));
    if (at < 0) {
      if (digits && this.wrong.push(t) >= MAX_WRONG) this.pending = [];   // someone is guessing
      return null;
    }
    this.pending.splice(at, 1);                          // one use only, either form
    this.read();
    const key = token(32);
    this.devices.push({ id: token(4), hash: hash(key), added: t, seen: t });
    this.devices = this.devices.slice(-MAX_DEVICES);
    this.save();
    return key;
  }

  // The paired device a request comes from, or null.
  device(req) {
    const key = cookies(req.headers.cookie)[COOKIE];
    if (!key || !/^[\w-]{20,80}$/.test(key)) return null;
    this.read();
    const h = hash(key), t = this.now();
    const d = this.devices.find(x => same(x.hash, h) && t - (x.seen || x.added || 0) < DEVICE_DAYS * 864e5);
    if (d && t - (d.seen || 0) > 864e5) { d.seen = t; try { this.save(); } catch {} }
    return d || null;
  }

  forget() {
    this.devices = [];
    this.pending = [];
    this.save();
  }

  cookie(key) {
    return `${COOKIE}=${key}; Path=/; HttpOnly; SameSite=Lax; Max-Age=${DEVICE_DAYS * 86400}`;
  }

  status() {
    this.read();
    return { enabled: true, url: this.url("/"), devices: this.devices.length };
  }
}

// What a phone sees of a session (see publicState in serve.js for the computer's view).
function phoneState(s) {
  return { ...s, name: "", word: "", label: s.label === "Interrupted" ? s.label : "" };
}

module.exports = { Phone, phoneState, addresses, isLanAddress, isLoopback, cookies, COOKIE, FILE, PAIR_TTL_MS };
