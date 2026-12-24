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

Restart the selected client and review the new hooks. In Codex CLI, use `/hooks` to review and trust the commands before starting a task. Client versions and organization settings may limit hook support. Watchwick does not change trust or permissions.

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
| Windows floating widget | `pythonw windows\pill.pyw` with Python 3 and Tk |
| Terminal status | `node term/glance.js` |
| Terminal watch | `node term/glance.js --watch` |
| Local JSON snapshot | `node term/glance.js --json` |
| macOS menu bar | `pip3 install rumps`, then run `python3 menubar/menubar.py` |

Drag the Windows widget to move it. Click to expand (hovering does not open it), then use the footer to switch themes, enable the system completion sound, hide tasks, auto-hide, toggle festive decorations (snow, string lights, a santa hat and a snowman; on automatically in December), reset the position or quit. Scroll the expanded list when many sessions are active. Web and native preferences are independent.

## What stays on disk

The default data folder is `~/.claude/pulse`. Set `PULSE_DIR` consistently for the agent and each display to use a separate folder.

- `sessions.d` holds current status, the working directory, transcript path, a shortened first prompt, tool label, timing and counters. SessionEnd removes the active record. Abrupt exits can leave stale records. Working sessions become idle after 15 minutes of inactivity and approvals after two hours.
- `usage.d` stores hashed per-session counters and transcript read positions. The chart shows the most recent seven local calendar days. Old files for closed sessions can remain on disk. Remove this directory with agents closed to reset usage history.
- `pill.json` contains Windows widget preferences. Browser preferences use local storage.

The web server listens on 127.0.0.1. Its session feed omits full directories and transcript paths. Local programs can still read the feed. Hiding task descriptions only changes the display. Use demo mode when sharing publicly.

## How counts work

The hooks observe the agent lifecycle. They read available usage metadata from the agent-provided transcript. Claude counts include reported cache creation and reads. Codex uses cumulative total-token records. Gemini uses available message totals. The first session-start snapshot acts as a baseline, so a resumed conversation's historical usage does not all count toward today.

The session number can include earlier conversation context. The daily chart records newly observed increases on the local date of the hook. Delayed writes, concurrent events, missing transcripts, changes to transcript formats or interrupted sessions can affect estimates. For billing, consult the provider's usage report.

## Verification

Run `node test/watchwick.test.js` to test hook events, installer changes, transcript counters, stale sessions, terminal output, HTTP responses and live updates with temporary data. No connected account is required.
