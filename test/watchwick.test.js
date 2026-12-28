"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
const {Readable, PassThrough} = require("node:stream");
const {once} = require("node:events");
const home = fs.mkdtempSync(path.join(os.tmpdir(),"pulse-test-"));
process.env.PULSE_DIR = path.join(home,"pulse");
process.env.CODEX_HOME = path.join(home,".codex");
process.env.PULSE_NO_CHAIN = "1"; // never spawn PowerShell from the test run
const core = require("../core/state");
const {configure,hooks} = require("../setup");
const {record,history,calendar} = require("../core/usage");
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
test("approval waits are timed, counted and kept as daily numbers",()=>{
 const ev={session_id:"waitcase",cwd:path.join(home,"storefront")};
 const file=path.join(core.SESSIONS_DIR,"waitcase");
 const today=()=>history().at(-1);
 const before=today();
 const backdate=sec=>{const s=JSON.parse(fs.readFileSync(file,"utf8"));s.waitSince-=sec;fs.writeFileSync(file,JSON.stringify(s))};
 handle("prompt","claude",ev);
 handle("permreq","claude",ev);
 const first=JSON.parse(fs.readFileSync(file,"utf8")).waitSince;
 assert.ok(first>0);
 handle("notify","claude",{...ev,notification_type:"permission_prompt"}); // same prompt, same clock
 assert.equal(JSON.parse(fs.readFileSync(file,"utf8")).waitSince,first);
 backdate(90);
 handle("post","claude",{...ev,tool_name:"Bash"});                       // approved: the tool ran
 let s=JSON.parse(fs.readFileSync(file,"utf8"));
 assert.equal(s.waitSince,0);assert.equal(s.waits,1);
 assert.ok(s.waitMs>=90000&&s.waitMs<92000);
 handle("permreq","claude",ev);backdate(30);
 handle("end","claude",ev);                                               // closing mid-prompt still counts
 const after=today();
 assert.equal(after.waits-before.waits,2);
 assert.ok(after.waitMs-before.waitMs>=120000);
 assert.ok(after.waitMax>=90000);
 const stored=fs.readdirSync(path.join(process.env.PULSE_DIR,"usage.d")).map(f=>fs.readFileSync(path.join(process.env.PULSE_DIR,"usage.d",f),"utf8")).join("");
 assert.ok(!stored.includes("storefront")&&!stored.includes("waitcase"));
});
test("the calendar keeps 26 weeks of daily totals and drops older ones",()=>{
 const at=n=>{const d=new Date();d.setHours(12,0,0,0);d.setDate(d.getDate()-n);return d};
 const file=path.join(home,"calendar.jsonl"), line=(id,o)=>JSON.stringify(claude(id,o))+"\n";
 const before=calendar().totals;
 fs.writeFileSync(file,line("c1",88));record("claude","calcase",file,false,at(190));          // 100 tokens
 fs.appendFileSync(file,line("c2",188));record("claude","calcase",file,false,at(100));        // 200
 fs.appendFileSync(file,line("c3",288));record("claude","calcase",file,false,at(0));          // 300
 const c=calendar(), added=c.totals.map((n,i)=>n-before[i]);
 assert.equal(c.totals.length,182);assert.equal(c.end,history().at(-1).date);
 assert.equal(added[181],300);assert.equal(added[81],200);
 assert.equal(added.reduce((a,n)=>a+n),500);                              // the 190-day-old one is gone
 assert.equal(history().length,7);                                        // the chart still shows a week
});
test("the process chain is read on start, once for older sessions, never in between",()=>{
 const ev={session_id:"chaincase",cwd:path.join(home,"storefront")};
 const file=path.join(core.SESSIONS_DIR,"chaincase");
 let calls=0;
 const chain=()=>{calls++;return [[4242,"claude.exe"],[77,"Code.exe"]]};
 handle("prompt","claude",ev,{chain});handle("pre","claude",{...ev,tool_name:"Read"},{chain});
 assert.equal(calls,0);                                                   // never on the hot path
 handle("stop","claude",ev,{chain});                                      // older session: filled once
 assert.equal(calls,1);
 assert.deepEqual(JSON.parse(fs.readFileSync(file,"utf8")).chain,[[4242,"claude.exe"],[77,"Code.exe"]]);
 handle("prompt","claude",ev,{chain});handle("stop","claude",ev,{chain});
 assert.equal(calls,1);
 handle("start","claude",ev,{chain:()=>{throw Error("no python")}});     // a failure keeps the old chain
 assert.equal(JSON.parse(fs.readFileSync(file,"utf8")).chain.length,2);
 handle("end","claude",ev);
 // A lookup that found nothing at start (timeout, no Python) is retried at the next Stop.
 let tries=0;
 handle("start","claude",ev,{chain:()=>{tries++;return []}});
 handle("prompt","claude",ev,{chain});handle("stop","claude",ev,{chain});
 assert.equal(tries,1);assert.equal(calls,2);
 assert.equal(JSON.parse(fs.readFileSync(file,"utf8")).chain.length,2);
 handle("end","claude",ev);
});
test("sessions are labelled with the app they run in",()=>{
 const c=(names,entrypoint)=>core.clientOf({entrypoint,chain:names.map((n,i)=>[100+i,n])});
 assert.equal(c(["pwsh.exe","codex.exe","ChatGPT.exe","ChatGPT.exe"]),"Desktop");          // Codex in the ChatGPT app
 assert.equal(c(["bash.exe","codex.exe","Codex.exe"]),"Desktop");                          // the Codex app
 assert.equal(c(["powershell.exe","codex.exe","Code.exe","Code.exe","explorer.exe"]),"VS Code"); // the VS Code extension
 assert.equal(c(["bash.exe","bash.exe","claude.exe","powershell.exe","Code.exe"]),"VS Code terminal");
 assert.equal(c(["bash.exe","claude.exe","pwsh.exe","OpenConsole.exe","WindowsTerminal.exe"]),"Terminal");
 assert.equal(c(["cmd.exe","node.exe","powershell.exe","explorer.exe"]),"CLI");           // a plain console
 assert.equal(c(["bash.exe","claude.exe","cmd.exe","pycharm64.exe"]),"JetBrains terminal");
 assert.equal(c([],"claude-desktop"),"Desktop");assert.equal(c([],"claude-vscode"),"VS Code");
 assert.equal(c([]),"CLI");assert.equal(core.clientOf({chain:"junk"}),"CLI");
 // On disk: the label is worked out on read, so sessions recorded before it existed get one too.
 fs.mkdirSync(core.SESSIONS_DIR,{recursive:true});
 const f=path.join(core.SESSIONS_DIR,"codex--labelcase");
 fs.writeFileSync(f,JSON.stringify({sessionId:"codex--labelcase",provider:"codex",state:"tool",ts:core.now(),started:true,
  chain:[[1,"pwsh.exe"],[2,"codex.exe"],[3,"ChatGPT.exe"]]}));
 assert.equal(core.snapshot().sessions.find(s=>s.sessionId==="codex--labelcase").client,"Desktop");
 // Merged with a Codex fallback record: the chain's app wins over a generic "CLI" from the rollout.
 const merged=core.mergeSessions([{sessionId:"x",ts:5,state:"tool",client:"Desktop"},
  {sessionId:"x",ts:6,state:"tool",observer:"watchwick-local-v2",against:"nope",entrypoint:"CLI",client:"CLI"}]);
 assert.equal(merged[0].client,"Desktop");
 fs.rmSync(f);
});
test("installing replaces hooks from another Watchwick copy, nobody else's",()=>{
 const {otherCopy}=require("../setup");
 const here=path.join(__dirname,"..").replaceAll("\\","/");
 const mine='node "'+here+'/hooks/update.js" prompt';
 assert.equal(otherCopy('node "C:/gone/old-watchwick/hooks/update.js" prompt',mine),true);       // moved or deleted
 assert.equal(otherCopy('node "'+here+'/hooks/update.js" prompt','node "C:/App/hooks/update.js" prompt'),true); // a real copy
 assert.equal(otherCopy('node "C:/gone/old/hooks/update.js" stop',mine),false);                   // another event
 assert.equal(otherCopy('node "C:/gone/old/hooks/update.js" prompt codex',mine),false);           // another agent
 assert.equal(otherCopy('node "'+home.replaceAll("\\","/")+'/hooks/update.js" prompt',mine),false); // a folder that isn't Watchwick
 assert.equal(otherCopy("python other.py",mine),false);
});
test("subagents are counted from their start and stop events",()=>{
 const ev={session_id:"subcase",cwd:path.join(home,"storefront")};
 const sess=()=>core.snapshot().sessions.find(s=>s.sessionId==="subcase");
 handle("prompt","claude",ev);
 handle("pre","claude",{...ev,tool_name:"Agent",tool_input:{description:"Explore"}});
 assert.equal(sess().label,"Delegating");
 handle("substart","claude",{...ev,agent_id:"a1",agent_type:"Explore"});
 handle("substart","claude",{...ev,agent_id:"a2",agent_type:"Plan"});
 handle("substart","claude",{...ev,agent_id:"a2"});                       // a repeat is not a third
 handle("substart","claude",ev);                                          // no id: counted anonymously
 assert.equal(sess().subagentCount,3);
 assert.equal(sess().state,"tool");assert.equal(sess().label,"Delegating"); // the main agent's state is kept
 handle("substop","claude",{...ev,agent_id:"a1"});handle("substop","claude",ev);
 assert.equal(sess().subagentCount,1);
 handle("permreq","claude",ev);handle("substop","claude",{...ev,agent_id:"a2"});
 assert.equal(sess().state,"permission");                                 // a subagent finishing doesn't answer it
 assert.equal(sess().subagentCount,0);
 handle("substart","claude",{...ev,agent_id:"a3"});handle("interrupt","claude",ev);
 assert.equal(sess().subagentCount,0);                                    // Esc cancels them
 assert.equal(core.subagentCount({subagents:[["old",1],["new",9000]]},9100),1); // a lost stop expires after 2 h
 handle("end","claude",ev);
});
test("a session looks stuck after repeated failures or a long silence",()=>{
 const ev={session_id:"stuckcase",cwd:path.join(home,"storefront")};
 const file=path.join(core.SESSIONS_DIR,"stuckcase");
 const sess=()=>core.snapshot().sessions.find(s=>s.sessionId==="stuckcase");
 const fail=tool=>{handle("pre","claude",{...ev,tool_name:tool});handle("post","claude",{...ev,tool_name:tool,hook_event_name:"PostToolUseFailure",error:"Exit code 1"})};
 handle("prompt","claude",ev);
 fail("Bash");fail("Bash");
 assert.equal(sess().stuck,"");
 fail("Bash");
 assert.equal(sess().stuck,"Bash failed 3× in a row");
 handle("prompt","claude",ev);handle("start","claude",ev);handle("prompt","claude",ev);
 fail("Bash");fail("Edit");fail("Bash");                                  // different tools: not the same loop
 assert.equal(sess().stuck,"");
 handle("post","claude",{...ev,tool_name:"Bash"});                         // a success resets the streak
 assert.equal(JSON.parse(fs.readFileSync(file,"utf8")).failStreak,0);
 const t=core.now();
 assert.equal(core.stuckReason({state:"thinking",ts:t-301},t),"No activity for 5m");
 assert.equal(core.stuckReason({state:"thinking",ts:t-299},t),"");
 assert.equal(core.stuckReason({state:"tool",ts:t-400},t),"");             // a tool may run a while
 assert.equal(core.stuckReason({state:"tool",ts:t-660},t),"One tool call running for 11m");
 assert.equal(core.stuckReason({state:"thinking",ts:t-400,subagents:[["a",t-10]]},t),""); // subagents are working
 assert.equal(core.stuckReason({state:"done",ts:t-9999,failStreak:5},t),"");
 // Ranking: an approval, then a stuck session, then plain work.
 const ranked=core.order([{sessionId:"w",state:"tool",ts:t},{sessionId:"s",state:"thinking",ts:t-400},
  {sessionId:"p",state:"permission",ts:t-1}],t).map(s=>s.sessionId);
 assert.deepEqual(ranked,["p","s","w"]);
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
 fs.writeFileSync(path.join(core.SESSIONS_DIR,"list"),'[1]');
 fs.writeFileSync(path.join(core.SESSIONS_DIR,"unknown"),'{"state":"bogus","ts":1}');
 assert.equal(core.snapshot().count,0);
 // A non-numeric timestamp must read as stale, not as a task that works forever.
 const badTs=path.join(core.SESSIONS_DIR,"badts");
 fs.writeFileSync(badTs,'{"state":"tool","ts":"abc"}');
 const snap=core.snapshot();
 assert.equal(snap.active,0);
 assert.equal(snap.best.state,"idle");
 for(const f of ["bad","temp.tmp","list","unknown","badts"])fs.rmSync(path.join(core.SESSIONS_DIR,f),{force:true});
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
