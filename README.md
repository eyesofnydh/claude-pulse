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

- **Overview** follows the highest-priority visible session. Pin a session to keep it in focus. The filter limits the list while the widget continues following the focused session.
- **Usage** shows daily and seven-day estimates by agent. Select a column to inspect a day. A dash means there is no reported usage. Below the chart, an amber line shows how long agents waited for your approval that day or week, how many approvals there were and the longest wait.
- **Approvals** show how long they have been waiting. The focus card's clock reads **Waiting on you** while an approval is open.
- **Floating widget** can be dragged, clicked for details or reduced to an icon. The browser widget stays inside its tab. For an always-on-top Windows overlay use the native widget below.
- **Settings** changes the indicator, compact mode, motion and task visibility. The speaker enables a two-note chime for observed completions in this tab. Sound starts off. The theme and widget preferences are saved in the browser.
- **Notifications** are off by default. Turn on **Notify me when an approval waits 30 seconds** in Settings and allow notifications for the page. A notification appears only while the tab is in the background, once per approval. Click it to return to the tab with that session pinned.
- **Demo mode** can be selected from the connection badge. An interrupted live stream shows an offline message while reconnecting. It never silently starts sample activity.

## Other displays

| Display | Run from the project folder |
| --- | --- |
| Windows floating widget ([details](#windows-widget)) | `pythonw windows\pill.pyw` with Python 3.10+ and Tk |
| Terminal status | `node term/glance.js` |
| Terminal watch | `node term/glance.js --watch` |
| Local JSON snapshot | `node term/glance.js --json` |
| macOS menu bar | `pip3 install rumps`, then run `python3 menubar/menubar.py` |
| Busylight or smart bulb ([details](#busylight-and-smart-bulbs)) | `node light/watch.js` |

## Windows widget

An always-on-top panel that follows the busiest session. It uses only the Python standard library (Tk and ctypes). Only one copy runs at a time, so launching it again is harmless.

**Placement.** Drag the widget to move it. It has three positions.

| Position | How to get there | Looks like |
| --- | --- | --- |
| Top notch | Release near the top edge | A dark panel hanging from the top edge, showing the focused session |
| Floating | Release anywhere else | A rounded card |
| Right side dock | Release near the right edge | A slim vertical panel flush with the edge |

To dock on the side, release with the cursor within about 80 px of the right edge, or with the widget's right side within about 50 px of it. A green bar on the widget's right side lights up while you are in that zone. Drag the side panel away from the edge to undock it. **Reset** in the footer returns the widget to the top notch.

**Side dock.** One slot per agent, always in the order Claude Code, Codex, Gemini CLI, each shown only when that agent has a session. A slot shows the state word and elapsed time only while it needs a look: thinking, working, waiting for approval, failed, or finished in the last 30 seconds. Calm slots shrink to just the mascot. Only the slot that is waiting for approval glows amber, and a failed one glows red. The panel itself stays neutral, so you can see which agent needs you. A small number marks an agent with several sessions.

Hover a slot for a card showing that agent's projects, states, timings and current tasks. Click a slot to list only that agent's sessions. **All sessions ›** in that list, or a right-click anywhere on the panel, opens the full list and settings. Both ends of the panel melt into the screen edge with a long S-curve. Slots grow and shrink smoothly as agents change state.

**Peek.** When nothing has needed a look for 20 seconds, the side panel tucks away into a thin sliver at the screen edge. It comes back when any agent needs a look, when you move the mouse to the edge beside it, or when you hover or click the sliver. Turn it off with the Peek toggle in the footer.

**Done toasts.** When a task finishes, a small card shows the agent, project and turn length for 4 seconds. On the side dock it appears beside that agent's slot, otherwise below the widget. Click it to dismiss. Several finishes within 4 seconds combine into one card. Turn toasts off in the footer.

**Jump to an agent.** Open the list and click a session to bring its window to the front: Windows Terminal, VS Code, a console window or the Claude app. The list closes after the jump. One editor process can own several windows, so Watchwick prefers the window whose title contains the project name. The hook records the agent's parent processes when a session starts. A session that started before this version is recorded at its next Stop. Until then, the footer reports that its window is not known yet.

**Approval waits.** An open approval shows how long it has waited, in the notch, side dock, hover card and list. With no icon under the cursor, the footer shows the time agents waited on you today and how many approvals there were.

**Notifications.** Turn on the bell in the footer to get a Windows notification when an approval has waited 30 seconds and that agent's window is not in front. Several approvals due together share one notification. Click it to jump to the agent's window. Do not disturb and the hotkey hide pause notifications. The completion sound setting also controls the notification sound. A temporary tray icon carries the notification and is removed when it closes.

**Top notch.** Besides the focused session, small mascots on the right show other agents that are working, waiting or failed.

**Mascots.** Each agent has an original pixel mascot. They are not the providers' logos.

| Agent | Mascot | While working | Needs approval | Done | Failed |
| --- | --- | --- | --- | --- | --- |
| Claude Code | Clawd, a clay block with tall eyes | Glances around | Looks toward the alert | — | — |
| Codex | Cody, a blue terminal-bot | Cursor types, antenna pulses | Amber eyes and antenna | Cursor turns green | Red eyes |
| Gemini CLI | Gem, a violet cut gem | A glint sweeps the crown | Amber eyes | Gold sparkle | Red eyes |

All three blink and wear a Santa hat in festive mode.

**Smooth edges.** Every rounded shape (the widget, the hover card and the toast) has anti-aliased edges and a soft shadow, drawn with Pillow (`pip install pillow`). Without Pillow the widget still works, with rougher edges and no shadow.

**Footer and shortcuts.** Click to expand (hovering does not open it). The footer is a row of icons. Hover one to see its name and state, for example "Sound: off". Icons that are on are drawn in the accent colour. The icons, from left to right:
- auto-hide when idle
- do not disturb
- completion sound
- light or dark theme
- hide task descriptions
- festive decorations: snow, string lights, Santa hats and a snowman, on automatically in December
- peek (on by default)
- done toasts (on by default)
- notifications when an approval waits 30 seconds (bell, off by default)
- reset position
- quit

The icons use the Windows icon font (Segoe Fluent Icons or Segoe MDL2 Assets). Without it the footer falls back to text buttons.

Scroll the expanded list when many sessions are active. **Ctrl+Alt+P** shows or hides the widget from anywhere and also turns DND off. The widget hides while a fullscreen app is in front on its own screen. Maximized windows do not count as fullscreen.

**Multiple monitors.** Docking, snapping and auto-hide use the screen the widget is on. Drag it to another screen to move it there. It remembers which screen's right edge it is docked to. On mixed display scaling, for example 100% and 150%, it keeps the size it started with.

**Start at login.** Add a shortcut to the Startup folder (press Win+R, type `shell:startup`) that runs `pythonw.exe` with the full path to `windows\pill.pyw`. The shortcut stops working if the project folder moves. To stop auto-start, delete the shortcut or disable it in Task Manager under Startup apps.

Web and native preferences are independent.

## Busylight and smart bulbs

A light on your desk can show what the agents are doing, so you can tell when one is waiting without looking at a screen. One light reflects every agent. The most important state wins:

| Light state | When | Default |
| --- | --- | --- |
| `approval` | Any agent is waiting for approval | Amber, blinking where supported |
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
- `light.json` holds your busylight targets and any access tokens they need. `light.lock` marks the running watcher.
- `pill.json` contains Windows widget preferences: position (`cx`, `top`), side dock (`dock`, `cy`, `mx`), theme and footer toggles. Delete it to reset the widget. Browser preferences use local storage.

The web server listens on 127.0.0.1. Its session feed omits full directories and transcript paths. Local programs can still read the feed. Hiding task descriptions only changes the display. Use demo mode when sharing publicly.

## How counts work

The hooks observe the agent lifecycle. They read available usage metadata from the agent-provided transcript. Claude counts include reported cache creation and reads. Codex uses cumulative total-token records. Gemini uses available message totals. The first session-start snapshot acts as a baseline, so a resumed conversation's historical usage does not all count toward today.

The session number can include earlier conversation context. The daily chart records newly observed increases on the local date of the hook. Delayed writes, concurrent events, missing transcripts, changes to transcript formats or interrupted sessions can affect estimates. For billing, consult the provider's usage report.

## Verification

These checks use temporary profiles and need no connected account.

| Command | Coverage |
| --- | --- |
| `npm test` | Hook events, installer, usage, handoff, terminal, dashboard API, stream, chimes and the busylight watcher |
| `python -B -m unittest discover -s test -v` | Rollout parsing, multiple clients, privacy, delayed events, recovery and shutdown |
| `python -B test/windows_smoke.py -v` | Windows desktop only. Runs a real Tk pill with fixture events, compares the dashboard and terminal, and counts intercepted sound and notification calls |
