# Watchwick

A local activity monitor for Claude Code, Codex and Gemini CLI. Watchwick shows what each connected coding agent is doing and brings approval requests to the top. Grant or deny permission in the original agent.

Created and maintained by **Nidhin**, the project's founder. This is an independent project.

## Try it in a minute

Open [web/index.html](web/index.html) directly in a browser. The **Demo mode** label means all projects, statuses and token counts are simulated. No installation or credentials are needed to preview the interface.

For live monitoring, use Node.js 20 or later. Run the following in the project folder.

```sh
node server/serve.js
```

Open [the local dashboard](http://127.0.0.1:7878/) or [the simulated dashboard](http://127.0.0.1:7878/?demo). An optional port number can follow the script name. No npm dependencies are required.

## Connect your coding agents

Run only the installer commands for the agents you want to monitor. Preview an installation first with `node setup.js preview codex` or substitute another agent. This prints the hook definitions without writing settings.

| Agent | Install | Settings |
| --- | --- | --- |
| Claude Code | `node setup.js install claude` | `~/.claude/settings.json` |
| Codex | `node setup.js install codex` | `$CODEX_HOME/hooks.json` or `~/.codex/hooks.json` |
| Gemini CLI | `node setup.js install gemini` | `~/.gemini/settings.json` |

Restart the selected client and review the new hooks. In Codex CLI, use `/hooks` to review and trust the commands before starting a task. In the Codex app, trust them from its hooks list. Client versions and organization settings may limit hook support. Watchwick does not change trust or permissions.

Watchwick observes **local activity**. Codex in VS Code, the desktop app and the CLI can report through native hooks or a supported local rollout. The Windows widget [fills gaps in Codex hooks](#local-codex-fallback) automatically. Claude Code and Gemini CLI use their native hooks. Cloud-only conversations without a local event feed cannot appear. Codex background jobs inside `CODEX_HOME` and subagent rollouts are excluded.

The installer saves a first-change backup with the suffix `.bak-pulse` when a settings file already exists. It requires valid JSON. For settings with comments, use the preview output to merge hooks manually. Existing Claude installations can still run `node setup.js install`. Use either the Claude plugin or the installer to avoid duplicate events.

To remove a connection, run `node setup.js uninstall codex` or replace `codex` with `claude` or `gemini`. Uninstall from the same folder before moving the project. Commands contain its absolute path.

Hook references are available for [Claude Code](https://code.claude.com/docs/en/hooks), [Codex](https://developers.openai.com/codex/hooks/) and [Gemini CLI](https://geminicli.com/docs/hooks/reference/).

## Use the dashboard

- **The title** sums up where things stand, for example "1 agent needs you, 2 working". The browser tab shows it too, with a dot in front when an agent needs you.
- **Overview** follows the highest-priority visible session. Your agents' mascots sit at a desk: laptops open while they work, a hop when they need you or finish, asleep when idle. Each says Reading, Editing, Running, Finding or Working while it uses a tool. Click a mascot to follow its session. Pin a session to keep it in focus. The filter limits the list while the widget continues following the focused session.
- **Usage** shows daily and seven-day estimates by agent. Select a column to inspect a day. A dash means there is no reported usage. Below the chart, an amber line shows how long agents waited for your approval that day or week. Hover it for the number of approvals and the longest wait.
- **Agent** names the agent and where it runs: `Desktop` (the Claude, ChatGPT or Codex app), `VS Code`, `Cursor`, `Windsurf` or `JetBrains` for an editor extension, `VS Code terminal` and similar for a terminal inside an editor, `Terminal` for Windows Terminal, and `CLI` otherwise. On Windows the label comes from the processes that started the agent. Elsewhere it comes from what the agent reports, which covers the Claude desktop app and Claude's VS Code extension. The widget's hover card shows the same label.
- **Approvals** show how long they have been waiting. The focus card's clock reads **Waiting on you** while an approval is open.
- **Looks stuck** appears in amber, ranked just below an approval, when a working session shows one of these signs: the same tool failed three times in a row, one tool call has run for 10 minutes with no other activity, or the agent has been thinking for 5 minutes with no activity at all. The reason is shown with it. These are signs, not proof. A long build can trip the 10-minute rule. Quiet-time checks pause while subagents run. After 15 minutes without activity a session counts as ended and goes idle.
- **Subagents** that Claude runs (the Agent or Task tool) are counted, for example "Working · 3 subagents". This needs the `SubagentStart` and `SubagentStop` hooks. Run `node setup.js install claude` again after updating to add them.
- **Floating widget** appears once you scroll past the card at the top. It can be dragged, clicked for details or reduced to an icon. The browser widget stays inside its tab. For an always-on-top Windows overlay use the native widget below.
- **Settings** changes the indicator, compact mode, motion and task visibility. The speaker enables a two-note chime for observed completions in this tab. Sound starts off. The theme and widget preferences are saved in the browser.
- **Notifications** are off by default. Turn on **Notify me when an approval waits 30 seconds or an agent looks stuck** in Settings and allow notifications for the page. A notification appears only while the tab is in the background, once per approval or stuck turn. Click it to return to the tab with that session pinned.
- **Demo mode** can be selected from the connection badge. An interrupted live stream shows an offline message while reconnecting. It never silently starts sample activity.

## Watch from your phone

Watchwick can share the dashboard with your phone on the same Wi-Fi. This is off unless you ask for it.

1. Run `npm run phone` (the same as `node server/serve.js --phone`).
2. The terminal shows a QR code and a 6-digit code. Scan the QR code with your phone's camera, or open the address on the phone and type the 6 digits. Each code works once, for 10 minutes. For another, open the dashboard on the computer and choose **Settings → Pair a phone** (or **Pair a phone…** in the Windows app's tray menu).
3. Add it to the home screen for an app icon that opens full screen: on iPhone, Safari's **Share → Add to Home Screen**; on Android, Chrome's menu **→ Add to home screen**.

On iPhone, the home-screen app keeps its own cookies, separate from Safari, so it may ask to be paired again the first time you open it. Type a fresh 6-digit code there. Ten wrong codes in 10 minutes cancel every open code. In the Windows app, turn on **Phone view on home Wi-Fi** in the tray menu instead of running `npm run phone`.

The first time, Windows may ask whether Node.js can use the network. Allow it on **private** networks only.

- **Read-only, and less than the computer sees.** A phone gets each session's state, project folder name, timing, token counts and the stuck reason. It never gets the first prompt or the task label, which can name files and commands. Pairing controls and notifications don't appear on the phone.
- **Paired phones only.** Pairing gives the phone a key in a cookie. Only a hash of the key is stored, in `phone.json`. Requests without a valid key, or sent to any other address for this computer, are refused. To sign every phone out, choose **Forget paired phones** in Settings or run `node server/serve.js --forget-phones`. A phone stays paired for 180 days after its last visit.
- **Which address.** Watchwick picks a home-network address (192.168.x.x, then 10.x.x.x, then 172.16–31.x.x) and skips virtual adapters such as WSL. If it picks the wrong one, pass `--host <address>`; the terminal lists the others. A Tailscale address (100.64–127.x.x) is used if there is no other, which lets the phone connect from outside the home through your tailnet.
- **Home networks only.** The connection is plain HTTP. Anyone on the same network who can watch traffic could see what the phone sees and copy its key. Don't use it on public or shared Wi-Fi.

For a push when an agent needs you, set up [phone alerts](#phone-alerts).

## Other displays

| Display | Run from the project folder |
| --- | --- |
| Windows floating widget ([details](#windows-widget)) | `pythonw windows\pill.pyw` with Python 3.10+ and Tk |
| Terminal status | `node term/glance.js` |
| Terminal watch | `node term/glance.js --watch` |
| Local JSON snapshot | `node term/glance.js --json` |
| macOS menu bar | `pip3 install rumps`, then run `python3 menubar/menubar.py` |
| Busylight or smart bulb ([details](#busylight-and-smart-bulbs)) | `node light/watch.js` |
| Phone view ([details](#watch-from-your-phone)) | `npm run phone` |
| Phone alerts ([details](#phone-alerts)) | `npm run alerts` once, then the widget or `npm run light` |

## Windows app

Watchwick installs as an ordinary Windows app: a Start menu entry, a tray icon, and an uninstaller in Settings → Apps. Python is not needed. Node.js is, because the agent hooks, the dashboard and the phone features run on it (it is usually already there when Claude Code, Codex or Gemini CLI is).

**Install.** Run `Watchwick-Setup-<version>.exe`. It installs for you only, into `%LOCALAPPDATA%\Programs\Watchwick`, with no administrator prompt. It offers to connect each agent it finds, to start Watchwick when you sign in, and to add a desktop icon. Connecting an agent replaces Watchwick hooks from any other copy, such as a cloned repository, so each event is recorded once. Windows SmartScreen may warn about an unknown publisher the first time, because the app is not code-signed. Choose **More info → Run anyway**.

**Tray icon.** Left-click it to show or hide the widget. Right-click it for the menu:

| Item | What it does |
| --- | --- |
| Open dashboard | Starts the dashboard if needed and opens it in your browser |
| Pair a phone… | Opens the dashboard straight to a new pairing code (when the phone view is on) |
| Show widget | The same as Ctrl+Alt+P |
| Jump to who needs you | The same as Ctrl+Alt+J |
| Phone view on home Wi-Fi | Serves the dashboard to paired phones. See [Watch from your phone](#watch-from-your-phone). Remembered between runs |
| Phone alerts and light | Pauses or resumes the light and [phone alerts](#phone-alerts). Shown when `light.json` exists |
| Start with Windows | Starts Watchwick when you sign in |
| Quit Watchwick | Closes the widget, the dashboard it started and the light watcher |

Opening Watchwick again while it runs brings the widget back instead of starting a second copy. Notifications use the same tray icon.

**Uninstall** from Settings → Apps. It removes the hooks it added and the sign-in entry. Your activity data in `~/.claude/pulse` stays.

**Build it yourself.** From the project folder:

```powershell
python -m venv build\venv
build\venv\Scripts\pip install pyinstaller pillow
build\venv\Scripts\python windows\build.py
```

This makes the app folder `dist\Watchwick` (`Watchwick.exe`, `watchwick-chain.exe`, which the hooks use to find an agent's window without Python, and the JavaScript side). With [Inno Setup 6](https://jrsoftware.org/isinfo.php) installed it also makes `dist\Watchwick-Setup-<version>.exe`. The recipe is in `windows\watchwick.spec` and `windows\installer.iss`. Set `PULSE_DEBUG=1` to have the app write problems it would otherwise hide to `~/.claude/pulse/debug.log`.

Running from source (`pythonw windows\pill.pyw`) gives the same widget and tray icon.

## Windows widget

An always-on-top panel that follows the busiest session. It uses only the Python standard library (Tk and ctypes). Only one copy runs at a time, so launching it again brings the running one back.

**Placement.** Drag the widget to move it. It has three positions.

| Position | How to get there | Looks like |
| --- | --- | --- |
| Top notch | Release near the top edge | A dark panel hanging from the top edge, showing the focused session |
| Floating | Release anywhere else | A rounded card |
| Right side dock | Release near the right edge | A slim vertical panel flush with the edge |

To dock on the side, release with the cursor within about 80 px of the right edge, or with the widget's right side within about 50 px of it. A green bar on the widget's right side lights up while you are in that zone. Drag the side panel away from the edge to undock it. **Reset position** in settings returns the widget to the top notch.

**Side dock.** One slot per agent, always in the order Claude Code, Codex, Gemini CLI, each shown only when that agent has a session. A slot shows the state word and elapsed time only while it needs a look: thinking, working, waiting for approval, failed, or finished in the last 30 seconds. Calm slots shrink to just the mascot. While an agent uses a tool, the word says what kind: Reading, Editing, Running, Finding (searches), or Working for anything else. It never names files or commands, and with "Hide tasks" on it is always Working. Each word stays up for at least a second so it doesn't flicker. When a task finishes, the mascot hops in a green glow. A soft glow pulses behind a mascot while its agent is busy or needs you; "Reduce motion" turns these animations off. Only the slot that is waiting for approval glows amber, and a failed one glows red. The panel itself stays neutral, so you can see which agent needs you.

**Session dots.** An agent with several sessions has a dot for each beside its mascot: pulsing gold is working, green has finished and you haven't looked yet, large orange needs you, red failed, grey is idle. A green dot stays until you open that agent's list or the session starts working again, for up to an hour, and the side bar doesn't tuck away while one is showing. With more than three sessions it shows the three most important and a count of the rest.

Hover a slot for a card showing that agent's projects, states, timings and current tasks. Click a slot to list only that agent's sessions. **All sessions ›** in that list, or a right-click anywhere on the panel, opens the full list and settings. Both ends of the panel melt into the screen edge with a long S-curve. Slots grow and shrink smoothly as agents change state.

**Peek.** When nothing has needed a look for 20 seconds, the side panel tucks away into a thin sliver at the screen edge. It comes back when any agent needs a look, when you move the mouse to the edge beside it, or when you hover or click the sliver. Turn it off with "Tuck side bar" in settings.

**Done toasts.** When a task finishes, a small card shows the agent, project and turn length for 4 seconds. On the side dock it appears beside that agent's slot, otherwise below the widget. Click it to dismiss. Several finishes within 4 seconds combine into one card. Turn them off with "Finish card" in settings.

**Jump to an agent.** Open the list and click a session to bring its window to the front: Windows Terminal, VS Code, a console window or the Claude app. The list closes after the jump. One editor process can own several windows, so Watchwick prefers the window whose title contains the project name. The hook records the agent's parent processes when a session starts. A session that started before this version is recorded at its next Stop. Until then, the footer reports that its window is not known yet.

**Approval waits.** An open approval shows how long it has waited, in the notch, side dock, hover card and list. With no icon under the cursor, the footer shows the time agents waited on you today and how many approvals there were.

**Notifications.** Turn on "Approval reminder" in settings to get a Windows notification when an approval has waited 30 seconds, or a session looks stuck, and that agent's window is not in front. Several approvals due together share one notification. Click it to jump to the agent's window. Do not disturb and the hotkey hide pause notifications. The completion sound setting also controls the notification sound. A temporary tray icon carries the notification and is removed when it closes.

**Top notch.** Besides the focused session, small mascots on the right show other agents that are working, waiting or failed.

**Mascots.** Each agent has an original pixel mascot. They are not the providers' logos.

| Agent | Mascot | While working | Needs approval | Done | Failed |
| --- | --- | --- | --- | --- | --- |
| Claude Code | Clawd, a clay block with tall eyes | Glances around | Looks toward the alert | — | — |
| Codex | Cody, a blue terminal-bot | Cursor types, antenna pulses | Amber eyes and antenna | Cursor turns green | Red eyes |
| Gemini CLI | Gem, a violet cut gem | A glint sweeps the crown | Amber eyes | Gold sparkle | Red eyes |

All three blink and wear a Santa hat in festive mode.

**Smooth edges.** Every rounded shape (the widget, the hover card and the toast) has anti-aliased edges and a soft shadow, drawn with Pillow (`pip install pillow`). Without Pillow the widget still works, with rougher edges and no shadow.

**Welcome tour.** The first time the widget opens, three short cards beside it explain the session dots, the clicks and the hotkeys. **Skip** closes it for good, and "Show tour" in settings plays it again. Finish cards are not shown while the tour is open.

**Footer and settings.** Click to expand (hovering does not open it). The footer has four icons: completion sound, hide task names, settings (the gear) and quit. Hover one to see its name and state, for example "Sound: off". The gear opens a settings page with a switch for each option. Hover one to see what it does. Click **‹ Settings** to go back to the list.

- **Look:** light theme; festive decorations (snow, string lights, Santa hats and a snowman, on automatically in December); reduce motion, which stops the looping animations and uses much less CPU; pill size (S, M or L), which scales the pill, side bar, list and cards together (side bar text never goes below its medium size)
- **Alerts:** sound when a task finishes; a card when a task finishes (on by default); a notification when an approval waits 30 seconds (off by default); do not disturb
- **Behaviour:** hide task names; hide the pill when idle; tuck the side bar away when idle (on by default); start with Windows; check GitHub daily for updates (off by default); show the welcome tour again
- **Reset position** at the bottom returns the widget to the top of the screen

The icons use the Windows icon font (Segoe Fluent Icons or Segoe MDL2 Assets). Without it the footer falls back to text buttons.

Scroll the expanded list when many sessions are active. **Ctrl+Alt+J** jumps straight to the agent that needs you: the approval that has waited longest, else a session that looks stuck, else a recent failure, else the busiest session. **Ctrl+Alt+P** shows or hides the widget from anywhere and also turns DND off. The widget hides while a fullscreen app is in front on its own screen. Maximized windows do not count as fullscreen.

**Multiple monitors.** Docking, snapping and auto-hide use the screen the widget is on. Drag it to another screen to move it there. It remembers which screen's right edge it is docked to. On mixed display scaling, for example 100% and 150%, it keeps the size it started with.

**Start at login.** Add a shortcut to the Startup folder (press Win+R, type `shell:startup`) that runs `pythonw.exe` with the full path to `windows\pill.pyw`. The shortcut stops working if the project folder moves. To stop auto-start, delete the shortcut or disable it in Task Manager under Startup apps.

Web and native preferences are independent.

## Busylight and smart bulbs

A light on your desk can show what the agents are doing, so you can tell when one is waiting without looking at a screen. One light reflects every agent. The most important state wins:

| Light state | When | Default |
| --- | --- | --- |
| `approval` | Any agent is waiting for approval | Amber, blinking where supported |
| `stuck` | A working session looks stuck | Orange |
| `failed` | A turn failed in the last 60 seconds | Red |
| `working` | Any agent is thinking or running a tool | Blue |
| `done` | A turn finished in the last 30 seconds | Green |
| `idle` | Nothing else applies | Off |

**Set up.**

1. Run `node light/watch.js init`. It writes an example `~/.claude/pulse/light.json`.
2. Keep the targets you use and delete the others (see below).
3. Run `node light/watch.js test`. It shows each state for 3 seconds so you can check the colours.
4. Run `node light/watch.js` (or `npm run light`) and leave it running. Ctrl+C turns the light off.

The Windows widget starts the watcher for you when `light.json` exists and Node.js is installed. The light turns off when the widget closes. Only one watcher runs per data folder. A second one exits and leaves the first in charge. The watcher reloads `light.json` when you save it. `node light/watch.js status` prints the current light state without sending anything.

**Targets.** `lights` is a list. Every target receives each state change.

- `webhook`: `{"type": "webhook", "url": "...", "method": "POST", "headers": {...}, "body": {...}}`. Without `body` it posts the variables below as JSON. Use this for Home Assistant, Node-RED, IFTTT or your own service.
- `wled`: `{"type": "wled", "url": "http://wled.local"}`. Sets the colour and brightness through the WLED JSON API, and uses the Blink effect for approvals.
- `command`: `{"type": "command", "command": ["program", "arg", "{hex}"]}`. Runs a local program for each change, for example a USB busylight's command-line tool. Arguments are passed directly, never through a shell.

**Variables.** Use them in URLs, bodies and command arguments as `{name}`. A value that is exactly one variable keeps its type, so `["{r}", "{g}", "{b}"]` becomes `[255, 159, 10]`.

`state`, `on`, `blink`, `color` (`#ff9f0a`), `hex` (`ff9f0a`), `r`, `g`, `b`, `brightness` (0–255), `percent`, `active`, `count`, `agent` (for example `Codex`) and `project`.

**Examples.** Home Assistant, calling the light service directly with a long-lived access token:

```json
{
  "lights": [{
    "type": "webhook",
    "url": "http://homeassistant.local:8123/api/services/light/turn_on",
    "headers": {"Authorization": "Bearer YOUR_TOKEN"},
    "body": {"entity_id": "light.desk", "rgb_color": ["{r}", "{g}", "{b}"], "brightness": "{brightness}"}
  }]
}
```

Turning a light on with brightness 0 switches it off in Home Assistant. For Philips Hue, LIFX and other bulbs, the Home Assistant route above is the simplest. A Home Assistant webhook trigger (`/api/webhook/<id>`) also works if you'd rather decide in an automation.

A USB busylight with the `busylight-for-humans` package (`pip install busylight-for-humans`):

```json
{"lights": [{"type": "command", "command": ["busylight", "on", "#{hex}"]}]}
```

**Options.** `states` changes a state's `color`, `blink`, `brightness`, `off` or `hold` (seconds a `done` or `failed` light stays on). `brightness` sets the default for all states. `repeatSec` resends the current state at that interval, for lights that forget. `includeProject: true` adds the project folder's name to `project`. It is empty by default.

**Privacy.** A target receives a fixed state word, a colour, counts and the agent's name. It never receives a prompt, task description, command or path. The project name is sent only with `includeProject`. `light.json` can hold access tokens, so `init` creates it readable only by you. A failing target is retried with growing gaps, up to a minute apart, and the others keep working.

## Phone alerts

A push to your phone when an agent needs you: an approval that has waited a minute, or a session that looks stuck. It sends nothing for ordinary progress, so it stays quiet while you're at the desk answering prompts. Each approval prompt and each stuck spell is announced once. Several at the same moment share one push.

**Quick setup with ntfy** (free, no account):

1. Run `npm run alerts`. It adds an `alerts` section to `~/.claude/pulse/light.json`, with a random topic name, and keeps any light settings already there.
2. Install the ntfy app on your phone and subscribe to the topic it prints. You can also scan the QR code to open the topic.
3. Run `node light/watch.js test-alert` to check.

Alerts are sent by the light watcher. The Windows widget starts it when `light.json` exists, so restart the widget after setup. Without the widget, run `npm run light`.

```json
"alerts": {
  "after": 60,
  "stuck": true,
  "includeProject": false,
  "to": [
    { "type": "ntfy", "topic": "watchwick-3f9c2a7d1b8e4f60", "click": "http://192.168.1.20:7878/" },
    { "type": "pushover", "token": "your-app-token", "user": "your-user-key" },
    { "type": "webhook", "url": "http://homeassistant.local:8123/api/webhook/watchwick-alert" },
    { "type": "command", "command": ["notify-send", "{title}", "{message}"] }
  ]
}
```

- `after`: seconds an approval waits before a push. The default is 60. The widget's own Windows notification comes at 30 seconds.
- `stuck`: set it to `false` for approvals only.
- `ntfy`: `server` is `https://ntfy.sh` unless you set another (a self-hosted ntfy, for example), and `token` adds an access token. `click` opens a page when you tap the push. Point it at the [phone view](#watch-from-your-phone) to land on the dashboard.
- `webhook` sends JSON with `title`, `message`, `priority`, `kind` (`approval` or `stuck`), `count`, `agent` and `project`. A `body` template can use those as `{title}` and so on, as for lights. With Home Assistant, an automation on that webhook can call your phone's notify service.
- `command` runs a program with an argument list, never through a shell.

**Privacy.** A push names the agent, says "needs approval" or "looks stuck", how long it has waited or why it looks stuck (a tool name and a count). The project folder's name is included only with `includeProject`. A push never carries a prompt, task label or path. On ntfy.sh anyone who knows the topic can read your alerts, so keep it hard to guess, as the setup does. If an alert can't be delivered, it is retried with growing gaps, up to 5 minutes apart.

## Local Codex fallback

Start the Windows widget as usual. `windows/pill.pyw` owns one background thread in `windows/codex_monitor.py`. Closing the widget stops that thread and removes the local records it owns. The original `Watchwick-Codex.py` and `.pyw` helpers are no longer needed. Keep only the normal Watchwick shortcut at sign-in. The widget claims the old bridge mutex, so the temporary companion card exits automatically.

1. Native hooks write the primary record in `sessions.d`. A Codex session uses the same `codex--<id>` across the hook, rollout and every display.
2. The worker looks for `sessions/YYYY/MM/DD/rollout-*.jsonl` under `CODEX_HOME` (default `%USERPROFILE%/.codex`). It checks all date folders about every three seconds so resumed conversations qualify. It polls known files about every 400 ms, reads complete appended lines and handles truncation and file replacement. It tracks up to 64 recently modified files, reads at most the last 2 MiB of a backlog and skips lines larger than 512 KiB.
3. The worker reads the `session_meta` header and supported `event_msg` and `response_item` events. Task starts, reasoning, tools and explicit endings produce Thinking, Working, Reading files, Editing files, Running command, Completed, Failed, Interrupted or Idle. A tool wrapped by a generic executor can show Working. Watchwick never guesses approval requests from a delay, message text or a command. Only an explicit permission event raises a fallback approval.
4. A 1.5-second grace period allows hooks to arrive. A missing step can be filled even if a previous hook was received. `sessions.d/local-codex--<id>` contains a small atomic snapshot. It can supersede only the native timestamp and state it was evaluated against. A fresh native hook wins immediately. `SessionEnd` leaves an ID and close time in `codex-ended.d` to prevent replays after restart. The running monitor prunes old markers.
5. The widget and `core/state.js` merge records before sorting, counting and notifying. The web dashboard and terminal read the same merged state. Live token counts take the larger cumulative reading once. Only native hooks update the seven-day chart, so fallback-only activity can be missing from history. Toast and sound settings remain independent for the Windows widget and each browser tab.

The fallback keeps local IDs, a hashed turn ID or timestamp, the project folder's last component, client, fixed status labels, timing and cumulative counts. It makes no network requests and stores no prompt, message, tool argument, command output, credential or transcript path. The normal hook records have their own fields described below. The Windows jump-to-window feature takes a short Win32 process snapshot at session start, or once at Stop for an older session. `PULSE_NO_CHAIN=1` disables that optional lookup.

### Troubleshooting Codex

- Run `python windows\codex_monitor.py --check` for a read-only, seven-day comparison by client. It prints only counts. A closed session may have removed its hook record. An empty result can mean the client uses another profile, writes no local rollout, or the file has no supported events.
- For a live check, start a local task in a project folder and run `node term/glance.js`. Compare with the pill and `http://127.0.0.1:7878/` after starting the dashboard. Use the same `CODEX_HOME` for Codex and the pill, and the same `PULSE_DIR` for all displays and hooks. If the profile is read-only the pill can still show in-memory fallback activity, but other displays cannot see those updates.
- Review the registered hook commands in the client if an installation moved. The fallback does not install or approve hooks. After updating Watchwick, quit the prior pill from the footer and open its normal Startup shortcut. A second launch while the pill is running exits without changing settings.
- A legacy `after_agent` or `notify` path warning is separate from Watchwick's eight Codex hooks. Inspect the top-level `notify` program and any nested `--previous-notify` chain in the client's configuration. A versioned binary can disappear after an update while the outer program and other handlers still exist. Repair the stale target through the owning integration. Preserve other handlers and hook trust entries. Watchwick never rewrites this chain.
- Abrupt exits without a terminal event time out to idle. A turn that starts and ends between polls may have no audible completion. The widget only alerts for a transition it observed. Oversized, unsupported or cloud-only events cannot be reconstructed.

## What stays on disk

The default data folder is `~/.claude/pulse`. Set `PULSE_DIR` consistently for the agent and each display to use a separate folder.

- `sessions.d` holds current status, the working directory, transcript path, a shortened first prompt, tool label, timing and counters. On Windows it also holds the agent's parent process IDs and program names, used only to find its window. SessionEnd removes the active record. Abrupt exits can leave stale records. Working sessions become idle after 15 minutes of inactivity and approvals after two hours.
- `usage.d` stores hashed per-session counters and transcript read positions, plus approval waits per day as numbers only: total time, count and longest wait. The chart shows the most recent seven local calendar days. Old files for closed sessions can remain on disk. Remove this directory with agents closed to reset usage history.
- `light.json` holds your busylight targets, phone alert destinations and any access tokens they need. `light.lock` marks the running watcher.
- `phone.json` lists paired phones: a random id, a hash of each phone's key and when it was added and last seen. Delete it to sign every phone out.
- `pill.json` contains Windows widget preferences: position (`cx`, `top`), side dock (`dock`, `cy`, `mx`), theme and settings. Delete it to reset the widget. Browser preferences use local storage.

The web server listens on 127.0.0.1, and also on your home-network address only when started with `--phone`. Its session feed omits full directories and transcript paths. Local programs can still read the feed. Hiding task descriptions only changes the display. Use demo mode when sharing publicly.

## How counts work

The hooks observe the agent lifecycle. They read available usage metadata from the agent-provided transcript. Claude counts include reported cache creation and reads. Codex uses cumulative total-token records. Gemini uses available message totals. The first session-start snapshot acts as a baseline, so a resumed conversation's historical usage does not all count toward today.

The session number can include earlier conversation context. The daily chart records newly observed increases on the local date of the hook. Delayed writes, concurrent events, missing transcripts, changes to transcript formats or interrupted sessions can affect estimates. For billing, consult the provider's usage report.

## Verification

These checks use temporary profiles and need no connected account.

| Command | Coverage |
| --- | --- |
| `npm test` | Hook events, installer, usage, handoff, terminal, dashboard API, stream, chimes, the busylight watcher, phone pairing and what a phone may see, phone alerts, and the QR encoder against reference grids |
| `python -B -m unittest discover -s test -v` | Rollout parsing, multiple clients, privacy, delayed events, recovery and shutdown |
| `python -B test/windows_smoke.py -v` | Windows desktop only. Runs a real Tk pill with fixture events, compares the dashboard and terminal, and counts intercepted sound and notification calls |
