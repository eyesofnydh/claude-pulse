"use strict";
// Phone view (pairing, what a phone may see), phone alerts and the QR encoder.
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path"), http = require("node:http");
const crypto = require("node:crypto");
const { execFile } = require("node:child_process");
const dir = fs.mkdtempSync(path.join(os.tmpdir(), "watchwick-phone-"));
process.env.PULSE_DIR = dir;
process.env.PULSE_NO_CHAIN = "1";
const core = require("../core/state");
const qr = require("../core/qr");
const alerts = require("../core/alerts");
const { handle } = require("../hooks/update");
const { createServer } = require("../server/serve");
const { Phone, addresses, COOKIE } = require("../server/phone");
test.after(() => fs.rmSync(dir, { recursive: true, force: true }));

// ---- QR ---------------------------------------------------------------------
// segno-style data codewords: terminator, then a whole zero byte (segno 1.6.6 always
// adds one in byte mode). Built from these, our grids are identical to segno's; the
// hashes below were checked against segno for every case.
function segnoData(text) {
  const bytes = [...Buffer.from(text)], cb = v => v <= 9 ? 8 : 16;
  let ver = 1;
  while (4 + cb(ver) + 8 * (bytes.length + 1) > qr.dataCodewords(ver) * 8) ver++;
  const bits = [], put = (v, l) => { for (let i = l - 1; i >= 0; i--) bits.push((v >>> i) & 1); };
  put(4, 4); put(bytes.length, cb(ver)); for (const b of bytes) put(b, 8); put(0, 4); put(0, 8 - bits.length % 8);
  const data = [];
  for (let i = 0; i < bits.length; i += 8) data.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  for (let pad = 0xec; data.length < qr.dataCodewords(ver); pad ^= 0xec ^ 0x11) data.push(pad);
  return { data, ver };
}
const gridHash = rows => crypto.createHash("sha256").update(rows.map(r => r.map(d => d ? 1 : 0).join("")).join("\n")).digest("hex").slice(0, 16);

test("QR grids match a reference encoder across versions, block layouts and masks", () => {
  const cases = [
    ["hi", 0, 1, "6909d87f8016c164"],                                                // one block
    ["http://192.168.1.23:7878/pair?k=Zq3v9XbT0aL2mN7pR4sW8yC1", 5, 4, "1e635cf369ce04f6"], // two blocks
    ["x".repeat(100), 6, 6, "2e4bce8a5cd88191"],                                    // four blocks
    ["a".repeat(170), 2, 9, "d0cf27468e2c7854"],                                    // version bits, short+long blocks
  ];
  for (const [text, mask, ver, hash] of cases) {
    const { data, ver: v } = segnoData(text);
    assert.equal(v, ver);
    assert.equal(gridHash(qr.build(data, v, mask)), hash, text.slice(0, 12));
  }
});

test("QR codes read back as the text, with finder patterns, any size up to version 10", () => {
  const rows = qr.encode("hi", { mask: 0 });
  assert.equal(rows.length, 21);
  for (const [x, y] of [[0, 0], [14, 0], [0, 14]])                  // the three 7x7 finder squares
    for (let i = 0; i < 7; i++) assert.ok(rows[y][x + i] && rows[y + i][x] && rows[y + 6][x + i] && rows[y + i][x + 6]);
  // Unmask and read the zigzag back: mode 0100, length 2, "h" "i", terminator, pads.
  const n = 21, fixed = (x, y) => x === 6 || y === 6 || (x < 9 && y < 9) || (x >= n - 8 && y < 9) || (x < 9 && y >= n - 8);
  const bits = [];
  for (let right = n - 1; right >= 1; right -= 2) {
    if (right === 6) right = 5;
    for (let v = 0; v < n; v++) for (let j = 0; j < 2; j++) {
      const x = right - j, y = ((right + 1) & 2) === 0 ? n - 1 - v : v;
      if (!fixed(x, y)) bits.push(+rows[y][x] ^ +((x + y) % 2 === 0));
    }
  }
  const bytes = [];
  for (let i = 0; i + 8 <= 7 * 8; i += 8) bytes.push(parseInt(bits.slice(i, i + 8).join(""), 2));
  assert.deepEqual(bytes, [0x40, 0x26, 0x86, 0x90, 0xec, 0x11, 0xec]);
  assert.equal(qr.encode("https://ntfy.sh/watchwick-0123456789abcdef").length, 29);
  assert.equal(qr.encode("y".repeat(213)).length, 57);
  assert.throws(() => qr.encode("y".repeat(214)), /too long/);
  assert.match(qr.svg(rows), /^<svg [^>]*viewBox="0 0 29 29"/);
  assert.equal(qr.terminal(rows).split("\n").length, 13);
});

// ---- phone view -------------------------------------------------------------
function call(port, pathname, { method = "GET", host = "phone.test:" + port, headers = {} } = {}) {
  return new Promise((resolve, reject) => {
    const req = http.request({ host: "127.0.0.1", port, path: pathname, method, headers: { Host: host, ...headers } }, res => {
      let body = "";
      res.setEncoding("utf8");
      res.on("data", c => { body += c; });
      res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body }));
    });
    req.on("error", reject);
    req.end();
  });
}

test("a phone sees the dashboard only after pairing, and less than the computer", async () => {
  const ev = { session_id: "phonecase", cwd: path.join(dir, "storefront") };
  handle("prompt", "claude", { ...ev, prompt: "Rotate the secret API keys" });
  handle("pre", "claude", { ...ev, tool_name: "Edit", tool_input: { file_path: "/x/secrets.env" } });
  const phone = new Phone({ host: "phone.test", port: 0 });
  const app = createServer({ phone });
  await new Promise(r => app.listen(0, "127.0.0.1", r));
  const port = app.address().port;
  phone.port = port;
  const local = { host: "127.0.0.1:" + port };
  try {
    // Not paired yet.
    let r = await call(port, "/");
    assert.equal(r.status, 403);
    assert.match(r.body, /isn’t paired/);
    assert.equal((await call(port, "/state")).status, 403);
    assert.equal((await call(port, "/events")).status, 403);

    // Pairing links come only from the computer, and only with the header another site can't send.
    assert.equal((await call(port, "/phone/pair", { method: "POST", ...local })).status, 403);
    assert.equal((await call(port, "/phone/pair", { method: "POST", headers: { "X-Watchwick": "1" } })).status, 403);
    r = await call(port, "/phone/pair", { method: "POST", ...local, headers: { "X-Watchwick": "1" } });
    const pair = JSON.parse(r.body);
    assert.match(pair.svg, /^<svg/);
    const link = new URL(pair.url);
    assert.equal(link.host, "phone.test:" + port);

    // The link works once.
    r = await call(port, link.pathname + link.search);
    assert.equal(r.status, 303);
    assert.equal(r.headers.location, "/");
    const setCookie = r.headers["set-cookie"][0];
    assert.match(setCookie, /HttpOnly/);
    assert.match(setCookie, /SameSite=Lax/);
    const cookie = setCookie.split(";")[0];
    r = await call(port, link.pathname + link.search);
    assert.equal(r.status, 403);
    assert.match(r.body, /expired/);

    // Paired: state without the prompt or the task label; the computer still sees both.
    r = await call(port, "/state", { headers: { Cookie: cookie } });
    assert.equal(r.status, 200);
    const seen = JSON.parse(r.body);
    assert.equal(seen.viewer, "phone");
    const row = seen.sessions.find(s => s.sessionId === "phonecase");
    assert.equal(row.state, "tool");
    assert.equal(row.project, "storefront");
    assert.ok(!/Rotate|secrets/.test(r.body));
    const mine = JSON.parse((await call(port, "/state", local)).body);
    assert.equal(mine.viewer, "local");
    assert.equal(mine.sessions.find(s => s.sessionId === "phonecase").name, "Rotate the secret API keys");
    assert.equal((await call(port, "/", { headers: { Cookie: cookie } })).status, 200);

    // Another name for this server (DNS rebinding), another site's script, a bad key: refused.
    assert.equal((await call(port, "/state", { host: "evil.test:" + port, headers: { Cookie: cookie } })).status, 403);
    assert.equal((await call(port, "/state", { headers: { Cookie: cookie, "Sec-Fetch-Site": "cross-site" } })).status, 403);
    assert.equal((await call(port, "/", { headers: { Cookie: cookie, "Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate" } })).status, 200);
    assert.equal((await call(port, "/state", { headers: { Cookie: COOKIE + "=" + "A".repeat(43) } })).status, 403);
    assert.equal((await call(port, "/phone", { headers: { Cookie: cookie } })).status, 404);  // no pairing controls on a phone

    // Only a hash of the device key is stored.
    const stored = fs.readFileSync(path.join(dir, "phone.json"), "utf8");
    assert.ok(!stored.includes(cookie.split("=")[1]));
    assert.equal(JSON.parse((await call(port, "/phone", local)).body).devices, 1);

    // Forget signs it out.
    r = await call(port, "/phone/forget", { method: "POST", ...local, headers: { "X-Watchwick": "1" } });
    assert.equal(JSON.parse(r.body).devices, 0);
    assert.equal((await call(port, "/state", { headers: { Cookie: cookie } })).status, 403);
  } finally { app.closeAllConnections(); app.close(); handle("end", "claude", ev); }
});

test("pairing codes expire after 10 minutes; without --phone nothing is shared", async () => {
  let clock = 1_000_000;
  const phone = new Phone({ file: path.join(dir, "phone-expiry.json"), host: "p", now: () => clock });
  const code = new URL(phone.pair().url).searchParams.get("k");
  clock += 10 * 60 * 1000 + 1;
  assert.equal(phone.redeem(code), null);
  const fresh = new URL(phone.pair().url).searchParams.get("k");
  assert.equal(phone.redeem("x" + fresh.slice(1)), null);
  assert.ok(phone.redeem(fresh));

  const app = createServer();
  await new Promise(r => app.listen(0, "127.0.0.1", r));
  const port = app.address().port;
  try {
    assert.equal((await call(port, "/state")).status, 403);
    assert.deepEqual(JSON.parse((await call(port, "/phone", { host: "localhost:" + port })).body), { enabled: false });
    assert.equal((await call(port, "/phone/pair", { method: "POST", host: "localhost:" + port, headers: { "X-Watchwick": "1" } })).status, 409);
  } finally { app.closeAllConnections(); app.close(); }
});

test("the phone address is the home network, not a virtual adapter", () => {
  const v4 = (address, internal = false) => ({ family: "IPv4", address, internal });
  assert.deepEqual(addresses({
    "vEthernet (WSL)": [v4("172.20.48.1")],
    Tailscale: [v4("100.101.102.103")],
    "Wi-Fi": [v4("192.168.1.23"), { family: "IPv6", address: "fe80::1", internal: false }],
    Ethernet: [v4("169.254.10.2"), v4("10.0.0.5")],
    "Loopback Pseudo-Interface 1": [v4("127.0.0.1", true)],
    Public: [v4("8.8.4.4")],
  }), ["192.168.1.23", "10.0.0.5", "100.101.102.103"]);
});

// ---- phone alerts -----------------------------------------------------------
const T = 2_000_000;
const sess = (id, state, extra = {}) => ({ sessionId: id, provider: "claude", project: "storefront", state, ts: T,
  name: "Rotate the secret API keys", label: "Editing secrets.env", ...extra });
const snap = (...sessions) => ({ sessions });

test("alerts fire once per approval after a delay, and for stuck sessions", async () => {
  const cfg = { alerts: { after: 60, to: [{ type: "ntfy", topic: "watchwick-test" }] } };
  const sent = [];
  const pager = new alerts.Alerts(cfg, { sender: async (target, m) => { sent.push(m); } });
  const waiting = sess("a", "permission", { waitSince: T - 30 });
  assert.equal(await pager.tick(snap(waiting), T), null);                 // answered quickly at the desk: nothing
  const m = await pager.tick(snap(waiting), T + 30);
  assert.equal(m.title, "Claude Code needs approval");
  assert.equal(m.message, "Claude Code waiting 1m 00s");
  assert.equal(m.priority, "high");
  assert.equal(await pager.tick(snap(waiting), T + 90), null);            // once per prompt
  assert.equal(await pager.tick(snap(sess("a", "tool")), T + 100), null); // answered
  const again = sess("a", "permission", { waitSince: T + 110 });
  assert.ok(await pager.tick(snap(again), T + 175));                      // a new prompt is a new alert
  const stuck = sess("b", "thinking", { provider: "codex", stuck: "Bash failed 3× in a row", startedAt: T - 400 });
  const both = await pager.tick(snap(again, stuck, sess("c", "permission", { waitSince: T + 100, provider: "gemini" })), T + 180);
  assert.equal(both.title, "2 agents need you");
  assert.equal(both.message, "Codex: Bash failed 3× in a row\nGemini CLI waiting 1m 20s");
  assert.equal(sent.length, 3);
  for (const x of sent) assert.ok(!/Rotate|secrets|storefront/.test(JSON.stringify(x)));   // no prompt, label or project
  assert.deepEqual(alerts.due(snap(stuck), T, { alerts: { stuck: false } }), []);
  const named = alerts.message(alerts.due(snap(waiting), T + 60, { alerts: { includeProject: true } }), { alerts: { includeProject: true } });
  assert.equal(named.message, "storefront · Claude Code waiting 1m 30s");
});

test("a failed alert is retried with backoff; one working destination is enough", async () => {
  let fail = true, calls = 0;
  const cfg = { alerts: { after: 0, to: [{ type: "ntfy", topic: "t1" }] } };
  const pager = new alerts.Alerts(cfg, { sender: async () => { calls++; if (fail) throw Error("offline"); } });
  const w = snap(sess("a", "permission", { waitSince: T }));
  assert.equal(await pager.tick(w, T), null);
  assert.equal(await pager.tick(w, T + 5), null);       // backing off (10 s)
  assert.equal(calls, 1);
  fail = false;
  assert.ok(await pager.tick(w, T + 11));
  assert.equal(await pager.tick(w, T + 12), null);
  const mixed = new alerts.Alerts({ alerts: { after: 0, to: [{ type: "ntfy", topic: "a" }, { type: "ntfy", topic: "b" }] } },
    { sender: async t => { if (t.topic === "a") throw Error("down"); } });
  assert.ok(await mixed.tick(w, T));
  assert.equal(await mixed.tick(w, T + 1), null);
});

test("alert destinations: ntfy, pushover, webhook and command requests", () => {
  const m = { title: "Codex looks stuck", message: "Codex: No activity for 6m", priority: "default", kind: "stuck", count: 1, agent: "Codex", project: "" };
  const n = alerts.request({ type: "ntfy", topic: "watchwick-abc", click: "http://192.168.1.23:7878/" }, m);
  assert.equal(n.url, "https://ntfy.sh/");
  assert.deepEqual(n.body, { topic: "watchwick-abc", title: m.title, message: m.message, priority: 3, tags: ["warning"], click: "http://192.168.1.23:7878/" });
  assert.equal(alerts.request({ type: "ntfy", topic: "t", server: "https://ntfy.example.com", token: "tk" }, m).headers.Authorization, "Bearer tk");
  assert.throws(() => alerts.request({ type: "ntfy", topic: "has space" }, m), /topic/);
  assert.throws(() => alerts.request({ type: "ntfy", topic: "t", click: "javascript:alert(1)" }, m), /http/);
  assert.throws(() => alerts.request({ type: "ntfy", topic: "t", server: "file:///etc" }, m), /http/);
  const p = alerts.request({ type: "pushover", token: "a", user: "u" }, { ...m, priority: "high" });
  assert.equal(p.body.priority, 1);
  assert.throws(() => alerts.request({ type: "pushover" }, m), /token/);
  const w = alerts.request({ type: "webhook", url: "http://ha.local/api/webhook/x", body: { text: "{title}: {message}", n: "{count}" } }, m);
  assert.deepEqual(w.body, { text: "Codex looks stuck: Codex: No activity for 6m", n: 1 });
  assert.deepEqual(alerts.request({ type: "command", command: ["notify", "{title}"] }, m), { command: "notify", args: ["Codex looks stuck"] });
});

test("alerts setup keeps the light settings, and test-alert reaches a ntfy server", async () => {
  const file = path.join(dir, "light-alerts.json");
  fs.writeFileSync(file, JSON.stringify({ lights: [{ type: "wled", url: "http://wled.local" }] }));
  const watch = path.join(__dirname, "..", "light", "watch.js");
  const run = (...args) => new Promise(r => execFile(process.execPath, [watch, ...args, "--config", file],
    { env: { ...process.env, PULSE_DIR: dir } }, (err, out, errText) => r({ code: err ? err.code : 0, out, errText })));
  let r = await run("alerts");
  assert.equal(r.code, 0);
  let cfg = JSON.parse(fs.readFileSync(file, "utf8"));
  assert.equal(cfg.lights[0].type, "wled");
  const topic = cfg.alerts.to[0].topic;
  assert.match(topic, /^watchwick-[0-9a-f]{16}$/);
  assert.match(r.out, new RegExp(topic));
  r = await run("alerts");                                               // a second run keeps the topic
  assert.equal(JSON.parse(fs.readFileSync(file, "utf8")).alerts.to[0].topic, topic);

  const got = [];
  const ntfy = http.createServer((req, res) => {
    let body = "";
    req.on("data", c => { body += c; });
    req.on("end", () => { got.push({ path: req.url, body: JSON.parse(body) }); res.end("{}"); });
  });
  await new Promise(res => ntfy.listen(0, "127.0.0.1", res));
  try {
    cfg = JSON.parse(fs.readFileSync(file, "utf8"));
    cfg.alerts.to[0].server = "http://127.0.0.1:" + ntfy.address().port;
    fs.writeFileSync(file, JSON.stringify(cfg));
    r = await run("test-alert");
    assert.equal(r.code, 0, r.errText);
    assert.equal(got.length, 1);
    assert.equal(got[0].path, "/");
    assert.equal(got[0].body.topic, topic);
    assert.equal(got[0].body.title, "Watchwick test");
  } finally { ntfy.close(); }
});

// ---- home-screen app --------------------------------------------------------
test("home-screen icons and manifest load before pairing; a 6-digit code pairs too", async () => {
  const icon = require("../core/icon");
  const png = icon.png(64);
  assert.deepEqual([...png.subarray(0, 8)], [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  assert.equal(png.readUInt32BE(16), 64);
  assert.equal(icon.crc32(Buffer.from("123456789")), 0xcbf43926);          // the standard check value
  const px = icon.pixels(32);
  assert.equal(px[3], 0);                                                    // rounded corner: clear
  assert.equal(icon.pixels(32, { full: true })[3], 255);                     // full-bleed: opaque
  const ico = icon.ico([16, 256]);
  assert.equal(ico.readUInt16LE(4), 2);
  assert.equal(ico[6], 16);
  assert.equal(ico[22], 0);                                                  // 256 is written as 0

  const phone = new Phone({ file: path.join(dir, "phone-code.json"), host: "phone.test", port: 0 });
  const app = createServer({ phone });
  await new Promise(r => app.listen(0, "127.0.0.1", r));
  const port = app.address().port;
  phone.port = port;
  const post = (code) => new Promise((resolve, reject) => {
    const body = "code=" + encodeURIComponent(code);
    const req = http.request({ host: "127.0.0.1", port, path: "/pair", method: "POST",
      headers: { Host: "phone.test:" + port, "Content-Type": "application/x-www-form-urlencoded", "Content-Length": body.length } }, res => {
      let text = ""; res.on("data", c => { text += c; }); res.on("end", () => resolve({ status: res.statusCode, headers: res.headers, body: text }));
    });
    req.on("error", reject); req.end(body);
  });
  try {
    const m = await call(port, "/manifest.webmanifest");
    assert.equal(m.status, 200);
    assert.equal(m.headers["content-type"], "application/manifest+json");
    assert.equal(JSON.parse(m.body).display, "standalone");
    const touch = await call(port, "/icon-180.png");
    assert.equal(touch.status, 200);
    assert.equal(touch.headers["content-type"], "image/png");
    assert.equal((await call(port, "/icon-512.png", { host: "evil.test:" + port })).status, 403);
    const page = await call(port, "/");
    assert.match(page.body, /name="code"/);                                  // the unpaired page offers the code form

    const { code } = phone.pair();
    assert.match(code, /^\d{6}$/);
    const wrong = await post(code === "000000" ? "111111" : "000000");
    assert.equal(wrong.status, 403);
    assert.match(wrong.body, /didn’t work/);
    const ok = await post(code.slice(0, 3) + " " + code.slice(3));          // spaces are fine
    assert.equal(ok.status, 303);
    assert.match(ok.headers["set-cookie"][0], /^watchwick_phone=/);
    assert.equal((await post(code)).status, 403);                           // once only

    // Ten wrong codes in 10 minutes cancel the open codes.
    const next = phone.pair().code;
    for (let i = 0; i < 10; i++) await post(String((Number(next) + 1 + i) % 1e6).padStart(6, "0"));
    assert.equal((await post(next)).status, 403);
  } finally { app.closeAllConnections(); app.close(); }
});
