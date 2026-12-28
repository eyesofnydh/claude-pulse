Watchwick — a local activity monitor for Claude Code, Codex, and Gemini CLI. It watches your coding-agent sessions and surfaces their status in a floating pill, a web dashboard, and a tray.

## New in 0.4.0

- **Sharper pill:** smooth, anti-aliased mascots, icons and corners, a visible rim on any background, and only the session that needs you lights up in the open list.
- **Session count:** the collapsed pill now says how many sessions there are ("4 sessions") when it's following one of several.
- **Settings page:** click the gear in the open list for every option by name, with on/off switches. Includes a new **Reduce motion** option that stops the animations and uses much less CPU.
- **Activity calendar:** the dashboard's Usage page shows your last 26 weeks, one square per day. It starts from the days Watchwick already has and fills in from there. Daily totals only, kept on your computer.
- **Opt-in update check (off by default):** turn it on in the pill's settings and Watchwick checks GitHub once a day, showing a tray popup when a newer version is available. It's the app's only outbound request, sends nothing about you or your work, and stays silent when off.

## Install (Windows)

1. Download **Watchwick-Setup-0.4.0.exe** below and run it.
2. It's unsigned, so Windows SmartScreen will warn you — click **More info → Run anyway**. Your antivirus may also flag it briefly; that's expected for a new unsigned binary.
3. The installer adds a Start-menu entry, an uninstaller, and optional autostart + agent hooks.

MIT licensed.
