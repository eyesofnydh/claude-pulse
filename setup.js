#!/usr/bin/env node
"use strict";
const fs = require("node:fs"), os = require("node:os"), path = require("node:path");
const {saveJSON} = require("./core/usage");
const shared = {SessionStart:"start", SessionEnd:"end"};
const common = {...shared,UserPromptSubmit:"prompt",PreToolUse:"pre",PostToolUse:"post",
  PermissionRequest:"permreq",Stop:"stop",Interrupt:"interrupt"};
const events = {
  claude:{...common, Notification:"notify",PostToolUseFailure:"post",StopFailure:"interrupt",
    SubagentStart:"substart",SubagentStop:"substop"},
  codex:common,
  gemini:{...shared,BeforeAgent:"prompt",BeforeTool:"pre",AfterTool:"post",Notification:"notify",AfterAgent:"stop"}
};
const root = __dirname.replaceAll("\\","/");
function hooks(provider, dir=root) {
  return Object.fromEntries(Object.entries(events[provider]).map(([key,action]) => {
    const script = ["start","end"].includes(action) ? "lifecycle" : "update";
    const command = 'node "' + dir + '/hooks/' + script + '.js" ' + action +
      (provider === "claude" ? "" : " " + provider);
    return [key,[{hooks:[{type:"command", command}]}]];
  }));
}

// A Watchwick hook command from another copy (the installed app, a moved or older folder):
// same script and event, a folder that holds Watchwick or no longer exists. Installing
// replaces these, so one event never runs two copies.
function otherCopy(command, wanted) {
  const strip = c => String(c).replace(/^node "(.*)\/hooks\/(update|lifecycle)\.js" /,"");
  const m = /^node "(.*)\/hooks\/(?:update|lifecycle)\.js" /.exec(String(command || ""));
  if (!m || strip(command) !== strip(wanted)) return false;
  const dir = m[1];
  if (!fs.existsSync(dir)) return true;
  return fs.existsSync(path.join(dir,"setup.js")) && fs.existsSync(path.join(dir,"core","state.js"));
}

function configure(mode, provider, home=os.homedir()) {
  const folder = provider === "codex" && process.env.CODEX_HOME || path.join(home,"."+provider);
  const file = path.join(folder,provider === "codex" ? "hooks.json" : "settings.json");
  const exists = fs.existsSync(file);
  if (!exists && mode === "uninstall") return;
  // Refuse to rewrite malformed JSON, JSONC or an unexpected configuration.
  const config = exists ? JSON.parse(fs.readFileSync(file,"utf8").replace(/^\uFEFF/,"")) : {};
  const object = x => x && typeof x === "object" && !Array.isArray(x);
  if (!object(config) || ("hooks" in config && !object(config.hooks))) throw Error("Unexpected settings structure");
  const mine = hooks(provider);
  const original = JSON.stringify(config);
  config.hooks ||= {};
  for (const [name,groups] of Object.entries(mine)) {
    const old = config.hooks[name] ?? [];
    if (!Array.isArray(old)) throw Error("Unexpected hook group for " + name);
    const command = groups[0].hooks[0].command;
    const keep = old.flatMap(g => {
      if (!Array.isArray(g?.hooks)) return [g];
      const filtered = g.hooks.filter(h => h?.command !== command && !(mode === "install" && otherCopy(h?.command,command)));
      if (filtered.length === g.hooks.length) return [g];
      return filtered.length ? [{...g,hooks:filtered}] : [];
    });
    if (mode === "install") keep.push(...groups);
    if (keep.length) config.hooks[name] = keep;
    else delete config.hooks[name];
  }
  if (!Object.keys(config.hooks).length) delete config.hooks;
  if (original === JSON.stringify(config)) return;
  if (exists && !fs.existsSync(file+".bak-pulse")) fs.copyFileSync(file,file+".bak-pulse",fs.constants.COPYFILE_EXCL);
  saveJSON(file,config);
  return file;
}
if (require.main === module) {
  const [mode,provider="claude"] = process.argv.slice(2);
  if (!["install","uninstall","preview"].includes(mode) || !Object.hasOwn(events,provider)) {
    console.error("Usage: node setup.js install|uninstall|preview [claude|codex|gemini]");
    process.exitCode = 1;
  } else if (mode === "preview") console.log(JSON.stringify({hooks:hooks(provider)},null,2));
  else {
    try {
      const file = configure(mode,provider);
      console.log(file ? "Updated " + file : "No changes needed.");
      if (mode === "install") console.log("Restart " + provider + " and review the Watchwick hooks in your client.");
    } catch (err) { console.error("Could not update hooks.",err.message); process.exitCode = 1; }
  }
}
module.exports = {hooks,configure,otherCopy};
