Watchwick — a local activity monitor for Claude Code, Codex, and Gemini CLI. It watches your coding-agent sessions and surfaces their status in a floating pill, a web dashboard, and a tray.

## New in 0.4.0

- **Sharper pill:** smooth, anti-aliased mascots, icons and corners, a visible rim on any background, and only the session that needs you lights up in the open list.
- **Session count:** the collapsed pill now says how many sessions there are ("4 sessions") when it's following one of several.
- **Settings page:** click the gear in the open list for every option by name, with on/off switches. Includes a new **Reduce motion** option that stops the animations and uses much less CPU.
- **See what each agent is doing:** the side bar now says Reading, Editing, Running or Finding instead of just Working, and a soft glow pulses behind a busy mascot. When a task finishes, the mascot does a little hop in green.
- **Session dots:** with several sessions of one agent, the side bar shows a coloured dot for each instead of "×2". A green dot means one finished and you haven't looked yet.
- **Welcome tour:** three short cards explain the dots, clicks and hotkeys the first time the pill opens. Play it again from settings.
- **Pill size:** choose S, M or L in settings.
- **New dashboard:** your agents' mascots work at a desk at the top of the page, the title tells you who needs you, and rows that need attention light up.
- **Opt-in update check (off by default):** turn it on in the pill's settings and Watchwick checks GitHub once a day, showing a tray popup when a newer version is available. It's the app's only outbound request, sends nothing about you or your work, and stays silent when off.

## Install (Windows)

1. Download **Watchwick-Setup-0.4.0.exe** below and run it.
2. It's unsigned, so Windows SmartScreen will warn you — click **More info → Run anyway**. Your antivirus may also flag it briefly; that's expected for a new unsigned binary.
3. The installer adds a Start-menu entry, an uninstaller, and optional autostart + agent hooks.

MIT licensed.
