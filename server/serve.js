#!/usr/bin/env node
"use strict";
const http = require("node:http");
const fs = require("node:fs");
const path = require("node:path");
const core = require("../core/state");
const usage = require("../core/usage");
const PAGE = path.join(__dirname,"..","web","index.html");

// Share one stream source across tabs. Never send working directories,
// transcript paths, raw tool input or the full on-disk record to the web client.
function publicState(s) {
  const {sessionId,provider="claude",state,label,project,name,startedAt,ts,tokens,turns,turnMs,entrypoint,
    waitSince=0,waitMs=0,waits=0} = s;
  return {sessionId,provider:["claude","codex","gemini"].includes(provider) ? provider : "claude",
    state,label,project,name,startedAt,ts,tokens,turns,turnMs,entrypoint,waitSince,waitMs,waits,
    turnKey:s.turnKey};
}
function createServer() {
  const clients = new Set();
  let interval, last, history, checked = 0, day;
  function sample() {
    const date = new Date();
    if (!history || Date.now()-checked >= 3000 || day !== usage.key(date)) {
      history = usage.history(date); checked = Date.now(); day = usage.key(date);
    }
    const snap = core.snapshot();
    const sessions = snap.sessions.map(publicState);
    return JSON.stringify({sessions, names:snap.names, active:snap.active, count:snap.count,
      best:sessions[0] || {state:"idle"},history});
  }
  function tick() {
    const data = sample();
    if (data === last) return;
    last = data;
    for (const res of clients) res.write("data: " + data + "\n\n");
  }
  const server = http.createServer((req,res) => {
    const url = req.url.split("?")[0];
    res.setHeader("Cache-Control","no-store");
    res.setHeader("X-Content-Type-Options","nosniff");
    res.setHeader("Content-Security-Policy","default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'");
    if (!/^(localhost|127\.0\.0\.1)(:\d+)?$/i.test(req.headers.host || "") || req.headers["sec-fetch-site"] === "cross-site") {
      res.writeHead(403).end(); return;
    }
    if (url === "/events") {
      res.writeHead(200,{"Content-Type":"text/event-stream",Connection:"keep-alive"});
      if (!interval) { last = sample(); interval = setInterval(tick,450); }
      clients.add(res);
      res.write("retry: 1800\ndata: " + last + "\n\n");
      res.on("close",() => {
        clients.delete(res);
        if (!clients.size) { clearInterval(interval); interval = null; }
      });
    } else if (url === "/state") {
      res.writeHead(200,{"Content-Type":"application/json"}).end(sample());
    } else if (url === "/" || url === "/index.html") {
      fs.readFile(PAGE,(err,data) => {
        if (err) return res.writeHead(500).end("Dashboard unavailable");
        res.writeHead(200,{"Content-Type":"text/html; charset=utf-8"}).end(data);
      });
    } else res.writeHead(404).end();
  });
  return server;
}
if (require.main === module) {
  const port = Number(process.argv[2]) || 7878;
  createServer().listen(port,"127.0.0.1",() => console.log("Watchwick  http://127.0.0.1:"+port));
}
module.exports = {createServer};
