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

Codex hooks run only for **local tasks**, where Codex works in a folder on your machine. Examples are the Codex panel in VS Code and a folder workspace in the Codex app. ChatGPT chats and ChatGPT Projects run in the cloud, so they never appear in Watchwick. Codex's own background jobs run inside `CODEX_HOME`, for example memory consolidation, and are ignored.

The installer saves a first-change backup with the suffix `.bak-pulse` when a settings file already exists. It requires valid JSON. For settings with comments, use the preview output to merge hooks manually. Existing Claude installations can still run `node setup.js install`. Use either the Claude plugin or the installer to avoid duplicate events.

To remove a connection, run `node setup.js uninstall codex` or replace `codex` with `claude` or `gemini`. Uninstall from the same folder before moving the project. Commands contain its absolute path.

Hook references are available for [Claude Code](https://code.claude.com/docs/en/hooks), [Codex](https://developers.openai.com/codex/hooks/) and [Gemini CLI](https://geminicli.com/docs/hooks/reference/).

## Use the dashboard

- **Overview** follows the highest-priority visible session. Pin a session to keep it in focus. The filter limits the list while the widget continues following the focused session.
- **Usage** shows daily and seven-day estimates by agent. Select a column to inspect a day. A dash means there is no reported usage.
- **Floating widget** can be dragged, clicked for details or reduced to an icon. The browser widget stays inside its tab. For an always-on-top Windows overlay use the native widget below.
- **Settings** changes the indicator, compact mode, motion and task visibility. The speaker enables a two-note chime for observed completions in this tab. Sound starts off. The theme and widget preferences are saved in the browser.
- **Demo mode** can be selected from the connection badge. An interrupted live stream shows an offline message while reconnecting. It never silently starts sample activity.

## Other displays

| Display | Run from the project folder |
| --- | --- |
| Windows floating widget ([details](#windows-widget)) | `pythonw windows\pill.pyw` with Python 3 and Tk |
| Terminal status | `node term/glance.js` |
| Terminal watch | `node term/glance.js --watch` |
| Local JSON snapshot | `node term/glance.js --json` |
| macOS menu bar | `pip3 install rumps`, then run `python3 menubar/menubar.py` |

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
- reset position
- quit

The icons use the Windows icon font (Segoe Fluent Icons or Segoe MDL2 Assets). Without it the footer falls back to text buttons.

Scroll the expanded list when many sessions are active. **Ctrl+Alt+P** shows or hides the widget from anywhere and also turns DND off. The widget hides while a fullscreen app is in front on its own screen. Maximized windows do not count as fullscreen.

**Multiple monitors.** Docking, snapping and auto-hide use the screen the widget is on. Drag it to another screen to move it there. It remembers which screen's right edge it is docked to. On mixed display scaling, for example 100% and 150%, it keeps the size it started with.

**Start at login.** Add a shortcut to the Startup folder (press Win+R, type `shell:startup`) that runs `pythonw.exe` with the full path to `windows\pill.pyw`. The shortcut stops working if the project folder moves. To stop auto-start, delete the shortcut or disable it in Task Manager under Startup apps.

Web and native preferences are independent.

## What stays on disk

The default data folder is `~/.claude/pulse`. Set `PULSE_DIR` consistently for the agent and each display to use a separate folder.

- `sessions.d` holds current status, the working directory, transcript path, a shortened first prompt, tool label, timing and counters. SessionEnd removes the active record. Abrupt exits can leave stale records. Working sessions become idle after 15 minutes of inactivity and approvals after two hours.
- `usage.d` stores hashed per-session counters and transcript read positions. The chart shows the most recent seven local calendar days. Old files for closed sessions can remain on disk. Remove this directory with agents closed to reset usage history.
- `pill.json` contains Windows widget preferences: position (`cx`, `top`), side dock (`dock`, `cy`, `mx`), theme and footer toggles. Delete it to reset the widget. Browser preferences use local storage.

The web server listens on 127.0.0.1. Its session feed omits full directories and transcript paths. Local programs can still read the feed. Hiding task descriptions only changes the display. Use demo mode when sharing publicly.

## How counts work

The hooks observe the agent lifecycle. They read available usage metadata from the agent-provided transcript. Claude counts include reported cache creation and reads. Codex uses cumulative total-token records. Gemini uses available message totals. The first session-start snapshot acts as a baseline, so a resumed conversation's historical usage does not all count toward today.

The session number can include earlier conversation context. The daily chart records newly observed increases on the local date of the hook. Delayed writes, concurrent events, missing transcripts, changes to transcript formats or interrupted sessions can affect estimates. For billing, consult the provider's usage report.

## Verification

Run `node test/watchwick.test.js` to test hook events, installer changes, transcript counters, stale sessions, terminal output, HTTP responses and live updates with temporary data. No connected account is required.
