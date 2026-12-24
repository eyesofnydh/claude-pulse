"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
const {Readable, PassThrough} = require("node:stream");
const {once} = require("node:events");
const home = fs.mkdtempSync(path.join(os.tmpdir(),"pulse-test-"));
process.env.PULSE_DIR = path.join(home,"pulse");
process.env.CODEX_HOME = path.join(home,".codex");
const core = require("../core/state");
const {configure,hooks} = require("../setup");
const {record,history} = require("../core/usage");
const {handle} = require("../hooks/update");
const {createServer} = require("../server/serve");
const line = obj => JSON.stringify(obj)+"\n";
const event = {session_id:"abc",cwd:path.join(home,"storefront"),prompt:"Check a checkout flow"};
const claude = (id,o) => ({message:{id,role:"assistant",usage:{input_tokens:8,output_tokens:o,cache_read_input_tokens:4}}});
const codex = total => ({type:"event_msg",payload:{type:"token_count",info:{total_token_usage:{total_tokens:total}}}});
const sample = (provider,row) => {
 const file = path.join(home,provider+".jsonl");
 fs.writeFileSync(file,line(row));
 return file;
};
test.after(()=>{
 if(path.dirname(home)===path.resolve(os.tmpdir()) && path.basename(home).startsWith("pulse-test-"))
   fs.rmSync(home,{recursive:true,force:true});
});
test("all providers can share the same session ID and yield to approvals",()=>{
 for(const agent of ["claude","codex","gemini"]){
  handle("start",agent,event);handle("prompt",agent,event);
 }
 handle("pre","claude",{...event,tool_name:"Read",tool_input:{file_path:"src/cart.js"}});
 handle("notify","gemini",{...event,notification_type:"ToolPermission"});
 const snap=core.snapshot();
 assert.equal(snap.active,3);assert.equal(snap.best.provider,"gemini");
 assert.equal(snap.sessions.find(s=>s.provider==="claude").label,"Reading cart.js");
 handle("stop","gemini",event);handle("permreq","codex",event);
 assert.equal(core.snapshot().best.provider,"codex");
 assert.match(require("../term/glance").line(),/^Codex /);
 handle("interrupt","codex",event);
 assert.equal(core.snapshot().active,1);
 for(const agent of ["claude","codex","gemini"])handle("end",agent,event);
 assert.equal(core.snapshot().count,0);
});
test("Codex background jobs inside CODEX_HOME are not tracked",()=>{
 const job={session_id:"memjob",cwd:path.join(process.env.CODEX_HOME,"memories_v2"),prompt:"Consolidate"};
 handle("prompt","codex",job);handle("pre","codex",{...job,tool_name:"Bash"});
 assert.equal(fs.existsSync(path.join(core.SESSIONS_DIR,"codex--memjob")),false);
 const sibling={...job,session_id:"sibling",cwd:process.env.CODEX_HOME+"-work"};
 handle("prompt","codex",sibling);
 assert.equal(fs.existsSync(path.join(core.SESSIONS_DIR,"codex--sibling")),true);
 handle("end","codex",sibling);
});
test("a failed tool before a stop reports Failed; a recovered or aborted one does not",()=>{
 const ev={session_id:"failcase",cwd:path.join(home,"storefront")};
 // A real Bash failure (npm test exit 1) arrives as PostToolUseFailure → "post" handler.
 handle("prompt","claude",ev);
 handle("pre","claude",{...ev,tool_name:"Bash",tool_input:{command:"npm test"}});
 handle("post","claude",{...ev,tool_name:"Bash",hook_event_name:"PostToolUseFailure",error:"Exit code 1\nError: boom"});
 handle("stop","claude",ev);
 let s=core.snapshot().sessions.find(x=>x.sessionId==="failcase");
 assert.equal(s.state,"error");assert.equal(s.label,"Failed");
 handle("stop","claude",ev); // a duplicate Stop must not flip it back to Completed
 assert.equal(core.snapshot().sessions.find(x=>x.sessionId==="failcase").state,"error");
 handle("prompt","claude",ev); // a later successful tool clears the failure
 handle("post","claude",{...ev,tool_name:"Bash",tool_response:{stdout:"ok"}});
 handle("stop","claude",ev);
 assert.equal(core.snapshot().sessions.find(x=>x.sessionId==="failcase").state,"done");
 handle("prompt","claude",ev); // a user-aborted tool (is_interrupt) is not a failure
 handle("post","claude",{...ev,tool_name:"Bash",hook_event_name:"PostToolUseFailure",error:"Exit code 130",is_interrupt:true});
 handle("stop","claude",ev);
 assert.equal(core.snapshot().sessions.find(x=>x.sessionId==="failcase").state,"done");
 handle("end","claude",ev);
});
test("stale tasks stop timing, while approval prompts wait longer",()=>{
 const s={state:"tool",startedAt:1,ts:1};
 assert.equal(core.effective(s,902).startedAt,0);
 assert.equal(core.effective({...s,state:"permission"},902).state,"permission");
 assert.equal(core.effective({...s,state:"permission"},7202).state,"idle");
});
test("malformed records and bad IDs do not become sessions",()=>{
 for(const id of ["","..","../invalid","a/b"])handle("prompt","claude",{session_id:id});
 fs.writeFileSync(path.join(core.SESSIONS_DIR,"bad"),'{"state":');
 fs.writeFileSync(path.join(core.SESSIONS_DIR,"temp.tmp"),'{"state":"tool"}');
 assert.equal(core.snapshot().count,0);
});
test("Claude message deduplication, split lines and daily rollovers",()=>{
 const f=sample("claude",claude("one",3));
 const day=new Date(2025,8,1,17), next=new Date(2025,8,2,8);
 assert.equal(record("claude","a",f,false,day),15);
 fs.appendFileSync(f,line(claude("one",3))+line(claude("one",5))+'{"message":');
 assert.equal(record("claude","a",f,false,day),17);
 fs.appendFileSync(f,JSON.stringify(claude("two",8).message)+"}\n");
 assert.equal(record("claude","a",f,false,next),37);
 assert.equal(record("claude","a",f,false,next),37);
 assert.deepEqual(history(next).slice(-2).map(d=>d.claude),[17,20]);
 assert.equal(history(new Date(2025,8,10)).reduce((s,d)=>s+d.claude,0),0);
});
test("Codex cumulative readings exclude the pre-existing baseline",()=>{
 const f=sample("codex",codex(700));
 record("codex","b",f,true);
 fs.appendFileSync(f,line(codex(800))+line(codex(800))+line(codex(840)));
 assert.equal(record("codex","b",f),840);
 assert.equal(history().at(-1).codex,140);
});
test("Gemini JSON and JSONL tokens survive session end",()=>{
 const m={type:"gemini",id:"a",tokens:{total:137}};
 const f=path.join(home,"gemini.json");
 fs.writeFileSync(f,JSON.stringify({messages:[m]}));
 assert.equal(record("gemini","xyz",f),137);
 const g=sample("gemini",m);
 handle("stop","gemini",{...event,transcript_path:g});
 handle("end","gemini",event);
 assert.equal(history().at(-1).gemini,274);
 assert.equal(core.snapshot().count,0);
});
test("install and uninstall are idempotent and preserve unrelated hooks and backups",()=>{
 for(const provider of ["codex","claude","gemini"]){
  const file=path.join(home,"."+provider,provider==="codex"?"hooks.json":"settings.json");
  const config={theme:"dark",hooks:{SessionStart:[{hooks:[{type:"command",command:"my-other-pulse"}]}]}};
  fs.mkdirSync(path.dirname(file),{recursive:true});
  fs.writeFileSync(file,JSON.stringify(config));
  configure("install",provider,home);configure("install",provider,home);
  const installed=JSON.parse(fs.readFileSync(file));
  assert.equal(installed.hooks.SessionStart.length,2);
  assert.deepEqual(JSON.parse(fs.readFileSync(file+".bak-pulse")),config);
  configure("uninstall",provider,home);configure("uninstall",provider,home);
  assert.deepEqual(JSON.parse(fs.readFileSync(file)),config);
  fs.writeFileSync(file,"{invalid JSON");
  assert.throws(()=>configure("install",provider,home));
  assert.equal(fs.readFileSync(file,"utf8"),"{invalid JSON");
 }
});
test("plugin events match the standalone Claude installer",()=>{
 assert.deepEqual(hooks("claude","$"+"{CLAUDE_PLUGIN_ROOT}"),require("../hooks/hooks.json").hooks);
});
test("CLI hook reads stdin and returns only neutral Gemini JSON",async()=>{
 const input=Readable.from([Buffer.from(JSON.stringify(event))]), output=new PassThrough();
 require("../hooks/update").run("prompt","gemini",input,output);
 await once(input,"end");
 assert.equal(output.read().toString().trim(),"{}");
 assert.equal(core.snapshot().best.name,event.prompt);
 handle("end","gemini",event);
});
test("local API strips paths and the event stream publishes changes",async()=>{
 const app=createServer();
 await new Promise(resolve=>app.listen(0,"127.0.0.1",resolve));
 const url="http://127.0.0.1:"+app.address().port;
 const ctrl=new AbortController();
 const timeout=setTimeout(()=>ctrl.abort(),5000);
 try{
  handle("prompt","claude",event);
  const data=await (await fetch(url+"/state")).json();
  assert.equal(data.sessions.length,1);
  assert.equal(data.history.length,7);
  assert.ok(!JSON.stringify(data).includes("transcript"));
  assert.ok(!JSON.stringify(data).includes("cwd"));
  assert.equal((await fetch(url+"/setup.js")).status,404);
  const response=await fetch(url+"/events",{signal:ctrl.signal});
  const reader=response.body.getReader();
  const read=async()=>Buffer.from((await reader.read()).value).toString();
  assert.match(await read(),/"state":"thinking"/);
  handle("stop","claude",event);
  assert.match(await read(),/"state":"done"/);
  await reader.cancel();
 }finally{
  clearTimeout(timeout); ctrl.abort(); app.closeAllConnections();app.close();
 }
});
