#!/usr/bin/env node
"use strict";
// Watchwick dashboard server.
//
//   node server/serve.js [port]                   this computer only (http://127.0.0.1:7878)
//   node server/serve.js [port] --phone           also on the home network, for paired phones
//   node server/serve.js --phone --host <ip>      choose the network address yourself
//   node server/serve.js --forget-phones          sign every paired phone out
//   --parent <pid>                                exit when that process ends (the Windows app)
const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");
const core = require("../core/state");
const usage = require("../core/usage");
const qr = require("../core/qr");
const icon = require("../core/icon");
const { Phone, phoneState, addresses, isLanAddress, isLoopback } = require("./phone");
const PAGE = path.join(__dirname,"..","web","index.html");

// Share one stream source across tabs. Never send working directories,
// transcript paths, raw tool input or the full on-disk record to the web client.
const WORDS = Object.fromEntries(Object.entries({
  Reading:"Read read_file list_directory", Finding:"Grep Glob grep glob search_file_content WebSearch WebFetch web_fetch google_web_search",
  Editing:"Edit Write MultiEdit NotebookEdit apply_patch replace write_file",
  Running:"Bash PowerShell shell shell_command exec_command run_shell_command"
}).flatMap(([word,tools]) => tools.split(" ").map(t => [t,word])));
const LABEL_WORDS = {"Reading files":"Reading","Searching":"Finding","Searching web":"Finding","Editing files":"Editing","Running command":"Running"};
const toolWord = s => s.state !== "tool" ? "" : (s.tool ? Object.hasOwn(WORDS,s.tool) && WORDS[s.tool] : Object.hasOwn(LABEL_WORDS,s.label) && LABEL_WORDS[s.label]) || "";
function publicState(s) {
  const {sessionId,provider="claude",state,label,project,name,startedAt,ts,tokens,turns,turnMs,entrypoint,client,
    waitSince=0,waitMs=0,waits=0,stuck="",subagentCount=0} = s;
  return {sessionId,provider:["claude","codex","gemini"].includes(provider) ? provider : "claude",
    state,label,project,name,startedAt,ts,tokens,turns,turnMs,entrypoint,client,waitSince,waitMs,waits,stuck,subagentCount,
    turnKey:s.turnKey, word:toolWord(s)};
}

const notice = (title, body) => `<!DOCTYPE html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">` +
  `<title>Watchwick</title><body style="font:16px/1.5 system-ui,sans-serif;max-width:30em;margin:12vh auto;padding:0 22px;color:#222">` +
  `<h1 style="font-size:22px">${title}</h1><p>${body}</p></body>`;
const PAIR_FORM = `<form method="post" action="/pair" style="margin-top:22px">` +
  `<label for="code" style="display:block;font-weight:600">Or type the 6-digit code</label>` +
  `<input id="code" name="code" inputmode="numeric" autocomplete="one-time-code" maxlength="7" required ` +
  `style="font:24px ui-monospace,monospace;letter-spacing:4px;width:8em;padding:8px 10px;margin:8px 8px 0 0;border:1px solid #aaa;border-radius:8px">` +
  `<button style="font:16px system-ui;padding:11px 18px;border:0;border-radius:8px;background:#111b20;color:#6aefc4">Pair</button></form>`;
const pairPage = (wrong = false) => notice("This device isn’t paired",
  "On the computer running Watchwick, open the dashboard, then <b>Settings → Pair a phone</b>, and scan the code with this device." +
  (wrong ? `</p><p style="color:#b3261e">That code didn’t work. Codes work once, for 10 minutes.` : "") + "</p>" + PAIR_FORM + "<p>");
const NOT_PAIRED = pairPage();
// Home-screen icons and app details: nothing private, so a phone may load them before pairing.
const ASSETS = {
  "/manifest.webmanifest": () => ["application/manifest+json", JSON.stringify(icon.MANIFEST)],
  "/icon-180.png": () => ["image/png", icon.png(180, {full:true})],
  "/icon-192.png": () => ["image/png", icon.png(192)],
  "/icon-512.png": () => ["image/png", icon.png(512)],
  "/icon-maskable-512.png": () => ["image/png", icon.png(512, {full:true})],
};
const EXPIRED = notice("This pairing link has expired",
  "Each link works once, for 10 minutes. On the computer, open <b>Settings → Pair a phone</b> for a new one.");

// opts.phone: a Phone (see phone.js) to also serve paired phones; leave it out for this computer only.
function createServer({phone = null} = {}) {
  const channels = {local:{clients:new Set(), last:null}, phone:{clients:new Set(), last:null}};
  let interval, history, checked = 0, day;
  function sample(viewer = "local") {
    const date = new Date();
    if (!history || Date.now()-checked >= 3000 || day !== usage.key(date)) {
      history = usage.history(date); checked = Date.now(); day = usage.key(date);
    }
    const snap = core.snapshot();
    let sessions = snap.sessions.map(publicState);
    if (viewer === "phone") sessions = sessions.map(phoneState);
    return JSON.stringify({sessions, names:snap.names, active:snap.active, count:snap.count,
      best:sessions[0] || {state:"idle"},history,viewer});
  }
  function tick() {
    for (const [viewer,ch] of Object.entries(channels)) {
      if (!ch.clients.size) continue;
      const data = sample(viewer);
      if (data === ch.last) continue;
      ch.last = data;
      for (const res of ch.clients) res.write("data: " + data + "\n\n");
    }
  }
  const live = () => channels.local.clients.size + channels.phone.clients.size;
  function stream(res, viewer) {
    const ch = channels[viewer];
    res.writeHead(200,{"Content-Type":"text/event-stream",Connection:"keep-alive"});
    ch.last = sample(viewer);
    if (!interval) interval = setInterval(tick,450);
    ch.clients.add(res);
    res.write("retry: 1800\ndata: " + ch.last + "\n\n");
    res.on("close",() => {
      ch.clients.delete(res);
      if (!live()) { clearInterval(interval); interval = null; }
    });
  }
  const json = (res, code, body) => res.writeHead(code,{"Content-Type":"application/json"}).end(JSON.stringify(body));
  const html = (res, code, body, headers = {}) =>
    res.writeHead(code,{"Content-Type":"text/html; charset=utf-8",...headers}).end(body);

  function handler(req,res) {
    const url = req.url.split("?")[0];
    const host = String(req.headers.host || "").toLowerCase();
    res.setHeader("Cache-Control","no-store");
    res.setHeader("X-Content-Type-Options","nosniff");
    res.setHeader("Referrer-Policy","no-referrer");
    res.setHeader("Content-Security-Policy","default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'");
    // A link from another site (a ntfy notification, say) may open the page, nothing else.
    const page = url === "/" || url === "/index.html";
    const navigation = req.method === "GET" && req.headers["sec-fetch-mode"] === "navigate" && (page || url === "/pair");
    if (req.headers["sec-fetch-site"] === "cross-site" && !navigation) { res.writeHead(403).end(); return; }

    // This computer: a loopback connection that asked for localhost. Anything else is a phone.
    const local = isLoopback(req.socket.remoteAddress) && /^(localhost|127\.0\.0\.1)(:\d+)?$/.test(host);
    let viewer = "local";
    if (!local) {
      if (!phone || host !== phone.host + ":" + req.socket.localPort) { res.writeHead(403).end(); return; }
      if (url === "/pair" && req.method === "GET") {
        const key = phone.redeem(new URLSearchParams(req.url.split("?")[1] || "").get("k"));
        if (!key) return html(res,403,EXPIRED);
        res.writeHead(303,{Location:"/","Set-Cookie":phone.cookie(key)}).end();
        return;
      }
      if (url === "/pair" && req.method === "POST") {
        let body = "";
        req.setEncoding("utf8");
        req.on("data",part => { body += part; if (body.length > 512) req.destroy(); });
        req.on("end",() => {
          const key = phone.redeem(new URLSearchParams(body).get("code") || "");
          if (!key) return html(res,403,pairPage(true));
          res.writeHead(303,{Location:"/","Set-Cookie":phone.cookie(key)}).end();
        });
        return;
      }
      if (Object.hasOwn(ASSETS,url) && req.method === "GET") {
        const [type, body] = ASSETS[url]();
        res.setHeader("Cache-Control","max-age=86400");
        return void res.writeHead(200,{"Content-Type":type}).end(body);
      }
      if (!phone.device(req)) return page ? html(res,403,NOT_PAIRED) : void res.writeHead(403).end();
      viewer = "phone";
    }

    if (Object.hasOwn(ASSETS,url) && req.method === "GET") {
      const [type, body] = ASSETS[url]();
      res.setHeader("Cache-Control","max-age=86400");
      res.writeHead(200,{"Content-Type":type}).end(body);
    } else if (url === "/events") stream(res, viewer);
    else if (url === "/state") res.writeHead(200,{"Content-Type":"application/json"}).end(sample(viewer));
    else if (page) {
      fs.readFile(PAGE,(err,data) => {
        if (err) return res.writeHead(500).end("Dashboard unavailable");
        html(res,200,data);
      });
    } else if (viewer === "local" && url.startsWith("/phone")) {
      // Pairing is managed from this computer only. The custom header can't be sent by
      // another site's script without a CORS preflight, which this server never answers.
      if (url === "/phone" && req.method === "GET") return json(res,200,phone ? phone.status() : {enabled:false});
      if (req.method !== "POST" || req.headers["x-watchwick"] !== "1") return void res.writeHead(403).end();
      if (!phone) return json(res,409,{enabled:false});
      if (url === "/phone/pair") {
        const {url:link, code, expires} = phone.pair();
        return json(res,200,{url:link, code, expires, svg:qr.svg(qr.encode(link))});
      }
      if (url === "/phone/forget") {
        phone.forget();
        for (const r of channels.phone.clients) r.end();
        return json(res,200,phone.status());
      }
      res.writeHead(404).end();
    } else res.writeHead(404).end();
  }
  const server = http.createServer(handler);
  server.handler = handler;
  return server;
}

if (require.main === module) {
  const args = process.argv.slice(2);
  const opt = name => { const i = args.indexOf(name); return i >= 0 ? args[i + 1] : undefined; };
  const port = Number(args.find(a => /^\d+$/.test(a) && a !== opt("--host") && a !== opt("--parent"))) || 7878;
  if (args.includes("--forget-phones")) {
    new Phone().forget();
    console.log("Every paired phone is signed out.");
    process.exit(0);
  }
  let phone = null;
  if (args.includes("--phone")) {
    const host = opt("--host") || addresses()[0];
    if (!host || !/^\d{1,3}(\.\d{1,3}){3}$/.test(host)) {
      console.error(host ? "--host needs this computer's IPv4 address, like 192.168.1.20."
        : "No home-network address found. Connect to Wi-Fi, or pass --host <this computer's IPv4 address>.");
      process.exit(1);
    }
    if (!isLanAddress(host)) {
      console.error(`Refusing to serve the phone view on ${host}: it is not a private home-network address.\n` +
        "To keep the dashboard off the public internet, Watchwick only serves paired phones on a private\n" +
        "address — RFC-1918 (192.168.x.x, 10.x.x.x, 172.16-31.x.x) or Tailscale (100.64-127.x.x). Pass a home-network --host.");
      process.exit(1);
    }
    phone = new Phone({host, port});
  }
  const parent = Number(opt("--parent")) || 0;
  if (parent) setInterval(() => {
    try { process.kill(parent,0); } catch (e) { if (e.code !== "EPERM") process.exit(0); }
  },2000).unref();
  const server = createServer({phone});
  server.on("error",e => { console.error(`Dashboard unavailable on port ${port}: ${e.message}`); process.exit(2); });
  server.listen(port,"127.0.0.1",() => console.log("Watchwick  http://127.0.0.1:"+port));
  if (phone) {
    const lan = http.createServer(server.handler);
    lan.on("error",e => console.error(`Phone view unavailable on ${phone.host}:${port}: ${e.message}`));
    lan.listen(port,phone.host,() => {
      const {url, code} = phone.pair();
      const others = addresses().filter(a => a !== phone.host);
      console.log(`\nPhone view on: ${phone.url("/")}  (paired phones only)\n`);
      console.log("Scan with your phone's camera. The code works once, for 10 minutes:\n");
      console.log(qr.terminal(qr.encode(url)));
      console.log(`\n${url}\n\nOr open ${phone.url("/")} on the phone and type the code ${code.slice(0,3)} ${code.slice(3)}\n`);
      console.log("The phone must be on the same network. For another code: dashboard, Settings, Pair a phone.");
      if (others.length) console.log(`Wrong network? Restart with --host ${others.join(" or --host ")}`);
    });
  }
}
module.exports = {createServer, publicState};
