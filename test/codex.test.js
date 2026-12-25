"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const os = require("node:os");
const vm = require("node:vm");
const dir = fs.mkdtempSync(path.join(os.tmpdir(),"watchwick-codex-"));
process.env.PULSE_DIR = dir;
process.env.CODEX_HOME = path.join(dir, "codex");
const core = require("../core/state");
const {handle} = require("../hooks/update");
const {saveJSON} = require("../core/usage");
const {line, block} = require("../term/glance");
const {createServer} = require("../server/serve");
const sid = "codex--abc";
const native = path.join(core.SESSIONS_DIR,sid);
const local = path.join(core.SESSIONS_DIR,"local-"+sid);
const payload = {session_id:"abc",cwd:path.join(dir,"storefront"),turn_id:"turn-one"};
const observer = (extra={}) => ({
  sessionId:sid,observer:"watchwick-local-v2",provider:"codex",entrypoint:"VS Code",
  state:"tool",label:"Reading files",ts:core.now(),eventMs:Date.now()-1000,tokens:150,...extra
});
test.afterEach(()=>{
  for (const f of [native,local]) fs.rmSync(f,{force:true});
});
test.after(()=>{
  if (path.dirname(dir)===path.resolve(os.tmpdir()) && path.basename(dir).startsWith("watchwick-codex-"))
    fs.rmSync(dir,{force:true,recursive:true});
});

test("one session across terminal and web when a native stop beats a busy observer",async()=>{
  saveJSON(local,observer());
  assert.match(line(),/Reading files/);
  assert.match(block(0,"dots"),/Reading files/);
  handle("stop","codex",payload);
  assert.equal(core.snapshot().active,0);
  assert.match(line(),/done/);
  const app = createServer();
  await new Promise(resolve=>app.listen(0,"127.0.0.1",resolve));
  try {
    const res = await fetch("http://127.0.0.1:"+app.address().port+"/state");
    const snap = await res.json();
    assert.equal(snap.count,1);
    assert.equal(snap.sessions.length,1);
    assert.equal(snap.best.state,"done");
    assert.equal(snap.best.entrypoint,"VS Code");
    assert.equal(snap.best.tokens,150);
    assert.equal(snap.history.at(-1).codex,0);
    assert.ok(!JSON.stringify(snap).includes("turn-one"));
  } finally {app.closeAllConnections(); app.close();}
});

test("a sidecar can fill only the exact stalled revision and a new approval wins immediately",()=>{
  const hook = {sessionId:sid,provider:"codex",state:"thinking",ts:core.now(),eventMs:123456,tokens:175};
  saveJSON(native,hook);
  const row = observer({against:"123456:thinking",state:"idle",label:"Interrupted"});
  saveJSON(local,row);
  for (const rows of [[hook,row],[row,hook]]) {
    const merged = core.mergeSessions(rows);
    assert.equal(merged.length,1);
    assert.equal(merged[0].label,"Interrupted");
    assert.equal(merged[0].tokens,175);
  }
  assert.match(line(),/interrupted/);
  handle("permreq","codex",payload);
  assert.equal(core.snapshot().best.state,"permission");
  assert.equal(core.snapshot().active,1);
  fs.unlinkSync(native);
  assert.equal(core.snapshot().count,0);
});

test("Codex turn IDs dedupe prompts and protect newer turns against delayed stops",()=>{
  handle("prompt","codex",payload);
  handle("prompt","codex",payload);
  const first = core.snapshot().best;
  assert.equal(first.turns,1);
  const second = {...payload,turn_id:"turn-two"};
  handle("prompt","codex",second);
  handle("stop","codex",payload);
  assert.equal(core.snapshot().best.state,"thinking");
  assert.equal(core.snapshot().best.turns,2);
  assert.notEqual(core.snapshot().best.turnKey,first.turnKey);
  handle("interrupt","codex",second);
  assert.match(line(),/interrupted/);
  saveJSON(local,observer());
  handle("end","codex",second);
  assert.equal(core.snapshot().count,0);
  const marker=JSON.parse(fs.readFileSync(path.join(dir,"codex-ended.d",sid)));
  assert.deepEqual(Object.keys(marker).sort(),["closedMs","sessionId"]);
});

test("legacy observers yield to the hook without suppressing other agents",()=>{
  const row=observer({observer:"watchwick-local-v1"});
  const nativeRow={sessionId:sid,provider:"codex",state:"done",ts:core.now()};
  const agents=[{sessionId:"abc",state:"thinking"},{sessionId:"gemini--abc",state:"tool"}];
  const merged=core.mergeSessions([row,nativeRow,...agents]);
  assert.equal(merged.length,3);
  assert.equal(merged.find(x=>x.sessionId===sid).state,"done");
});

test("late tools and duplicate stops cannot reopen an interrupted or failed turn",()=>{
  for (const [status,label] of [["interrupted","Interrupted"],["failed","Failed"]]) {
    const ev = {...payload,turn_id:"turn-"+status};
    handle("prompt","codex",ev);
    handle("stop","codex",{...ev,status});
    assert.equal(core.snapshot().best.label,label);
    handle("pre","codex",{...ev,tool_name:"exec_command"});
    handle("post","codex",ev);
    handle("stop","codex",ev);
    assert.equal(core.snapshot().best.label,label);
    assert.equal(core.snapshot().active,0);
  }
});

test("web completion sound fires once per observed turn across handoffs and repeats",()=>{
  const html = fs.readFileSync(path.join(__dirname,"../web/index.html"),"utf8");
  const js = html.match(/<script>([\s\S]*?)<\/script>/)[1];
  new vm.Script(js); // syntax check the complete dashboard
  const code = js.slice(js.indexOf("const completedTurns="),js.indexOf("function setView("));
  let sounds=0;
  const ui={names:{codex:"Codex"},data:{sessions:[]},chime(){sounds++},render(){},place(){}};
  vm.runInNewContext(code,ui);
  const send=(state,key)=>ui.ingest({sessions:[observer({state,turnKey:key})]});
  send("done","old"); // reopening the dashboard
  assert.equal(sounds,0);
  send("tool","one");send("done","one");send("done","one");
  send("thinking","one");send("done","one"); // delayed native event, same turn
  assert.equal(sounds,1);
  send("thinking","two");send("idle","two");
  assert.equal(sounds,1);
  send("permission","three");send("done","three");
  assert.equal(sounds,2);
});
