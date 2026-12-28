"use strict";
// One rolling counter per source/session. No prompts, titles or paths in history.
const fs = require("node:fs");
const path = require("node:path");
const { createHash } = require("node:crypto");
const { ROOT } = require("./state");
const directory = path.join(ROOT, "usage.d");
const providers = ["claude", "codex", "gemini"];
const number = n => Number.isSafeInteger(n) && n > 0 ? n : 0;
const hash = s => createHash("sha256").update(s).digest("hex").slice(0, 32);
function key(date) {
  return [date.getFullYear(), String(date.getMonth()+1).padStart(2,"0"),
    String(date.getDate()).padStart(2,"0")].join("-");
}
const KEEP = 26 * 7;                    // days of daily totals kept for the activity calendar
function daysBack(date, n) {
  const d = new Date(date);
  d.setDate(d.getDate() - n);
  return key(d);
}
function week(date = new Date()) {
  return Array.from({length:7}, (_, i) => {
    const d = new Date(date);
    d.setDate(d.getDate() + i - 6);
    return {date:key(d), claude:0, codex:0, gemini:0, waitMs:0, waits:0, waitMax:0};
  });
}

function readJSON(file, fallback) {
  try { return JSON.parse(fs.readFileSync(file,"utf8")) || fallback; }
  catch { return fallback; }
}
function saveJSON(file, data) {
  const tmp = file + "." + process.pid + ".tmp";
  fs.mkdirSync(path.dirname(file), {recursive:true,mode:0o700});
  try {
    fs.writeFileSync(tmp,JSON.stringify(data),{mode:0o600});
    fs.renameSync(tmp,file);
  } finally { fs.rmSync(tmp,{force:true}); }
}

// Claude and Gemini can update the same message in several records. Keep a
// small window of message IDs and count only increases. Codex is cumulative.
function consume(row, cursor, provider) {
  if (provider === "codex") {
    const payload = row?.payload || row;
    const total = number(payload?.info?.total_token_usage?.total_tokens);
    cursor.total = Math.max(total, cursor.total);
    return;
  }
  const m = row?.message || row;
  const u = m?.usage;
  let total;
  if (provider === "claude" && u) {
    total = number(u.input_tokens) + number(u.output_tokens) +
      number(u.cache_read_input_tokens) + number(u.cache_creation_input_tokens);
  } else if (provider === "gemini") {
    total = number(m?.tokens?.total);
  }
  if (!total) return;
  if (m.id) {
    const id = hash(String(m.id));
    const prior = cursor.recent[id] || 0;
    if (total <= prior) return;
    cursor.recent[id] = total;
    total -= prior;
    const ids = Object.keys(cursor.recent);
    if (ids.length > 96) delete cursor.recent[ids[0]];
  }
  cursor.total += total;
}

function measure(file, provider, prior) {
  const stat = fs.statSync(file);
  if (!stat.isFile()) return;
  const identity = hash(file + "-" + stat.ino);
  const empty = () => ({identity, offset:0, total:0, recent:{}});
  if (provider === "gemini" && /\.json$/i.test(file)) {
    const data = readJSON(file,null);
    if (!Array.isArray(data?.messages)) return;
    const cursor = empty();
    for (const m of data.messages) consume(m,cursor,provider);
    return cursor;
  }
  // Read only bytes appended since the previous hook. A split JSON record
  // is re-read on the next hook, including a split UTF-8 sequence.
  const c = prior?.identity === identity && prior.offset <= stat.size ? prior : empty();
  if (stat.size === c.offset) return c;
  const fd = fs.openSync(file,"r");
  const buf = Buffer.allocUnsafe(65536);
  let carry = Buffer.alloc(0), pos = c.offset;
  try {
    while (pos < stat.size) {
      const n = fs.readSync(fd,buf,0,Math.min(buf.length,stat.size-pos),pos);
      if (!n) break;
      pos += n;
      const part = Buffer.concat([carry,buf.subarray(0,n)]);
      let start = 0, end;
      while ((end = part.indexOf(10,start)) !== -1) {
        try { consume(JSON.parse(part.toString("utf8",start,end)),c,provider); } catch {}
        start = end + 1;
      }
      carry = part.subarray(start);
      if (carry.length > 4*1024*1024) carry = Buffer.alloc(0);
    }
    c.offset = pos - carry.length;
    if (carry.length) {
      try { consume(JSON.parse(carry.toString()),c,provider); c.offset = pos; } catch {}
    }
    return c;
  } finally { fs.closeSync(fd); }
}

function record(provider, id, transcript, baseline = false, date = new Date()) {
  if (!transcript || !providers.includes(provider)) return 0;
  const file = path.join(directory, hash(provider + "/" + id) + ".json");
  const entry = readJSON(file,{provider,days:{}});
  const before = entry.cursor?.total || 0;
  const cursor = measure(transcript,provider,entry.cursor);
  if (!cursor) return before;
  const delta = baseline ? 0 : Math.max(0, cursor.total - before);
  const today = key(date), oldest = daysBack(date, KEEP - 1);
  if (delta) entry.days[today] = (entry.days[today] || 0) + delta;
  for (const d in entry.days) if (d < oldest) delete entry.days[d];
  entry.cursor = cursor;
  saveJSON(file,entry);
  return cursor.total;
}

// Time an agent sat on an approval prompt, per session and day. Numbers only:
// total milliseconds, how many prompts, and the longest single wait.
function recordWait(provider, id, ms, date = new Date()) {
  ms = number(Math.round(ms));
  if (!ms || !providers.includes(provider)) return;
  const file = path.join(directory, hash(provider + "/" + id) + ".json");
  const entry = readJSON(file,{provider,days:{}});
  const today = key(date), oldest = daysBack(date, KEEP - 1);
  const waits = entry.waits && typeof entry.waits === "object" ? entry.waits : {};
  const day = waits[today] || {ms:0, n:0, max:0};
  waits[today] = {ms:number(day.ms) + ms, n:number(day.n) + 1, max:Math.max(number(day.max), ms)};
  for (const d in waits) if (d < oldest) delete waits[d];
  entry.waits = waits;
  saveJSON(file,entry);
}

function history(date = new Date()) {
  const days = week(date);
  let files;
  try { files = fs.readdirSync(directory); } catch { return days; }
  for (const file of files) {
    if (!/^[a-f0-9]{32}\.json$/.test(file)) continue;
    const entry = readJSON(path.join(directory,file),null);
    if (!providers.includes(entry?.provider)) continue;
    for (const d of days) {
      d[entry.provider] += number(entry.days?.[d.date]);
      const w = entry.waits?.[d.date];
      if (w) { d.waitMs += number(w.ms); d.waits += number(w.n); d.waitMax = Math.max(d.waitMax, number(w.max)); }
    }
  }
  return days;
}
// Total tokens per day for the last KEEP days, oldest first; `end` is the last day.
function calendar(date = new Date()) {
  const at = new Map(Array.from({length:KEEP}, (_, i) => [daysBack(date, KEEP - 1 - i), i]));
  const totals = Array(KEEP).fill(0);
  let files = [];
  try { files = fs.readdirSync(directory); } catch {}
  for (const file of files) {
    if (!/^[a-f0-9]{32}\.json$/.test(file)) continue;
    const entry = readJSON(path.join(directory,file),null);
    if (!providers.includes(entry?.provider)) continue;
    for (const d in entry.days || {}) if (at.has(d)) totals[at.get(d)] += number(entry.days[d]);
  }
  return {end:key(date), totals};
}
module.exports = {record, recordWait, history, calendar, key, directory, readJSON, saveJSON};
