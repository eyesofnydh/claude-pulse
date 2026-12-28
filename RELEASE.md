# Releasing Watchwick v0.4.0

Everything below is already prepared locally. You just need to **log in to GitHub**, **push**, and **publish the release**. Do this from your own terminal on this machine.

---

## Current state (already done)

- ✅ Version bumped to `0.4.0` in `package.json` and `.claude-plugin/plugin.json`
- ✅ Committed on `main` as `731c5e9` — "Bump version to 0.4.0 for release"
- ✅ Installer built: `dist\Watchwick-Setup-0.4.0.exe` (~12.6 MB) — this is the file people download
- ✅ `gh` (GitHub CLI) installed at `C:\Program Files\GitHub CLI\gh.exe`
- ✅ All code (count chip, update check, connector, LICENSE) already on the remote
- ⬜ **Not yet pushed:** the version-bump commit
- ⬜ **Not yet published:** the GitHub Release

---

## Option A — GitHub CLI (recommended)

Open a **new** PowerShell window (so it sees the freshly installed `gh`), then:

### 1. Log in (one time)

```powershell
gh auth login
```

Choose: **GitHub.com → HTTPS → Login with a web browser**. Sign in as an account that can push to `eyesofnydh/claude-pulse`. This also sets up git so `git push` works over HTTPS.

Verify:

```powershell
gh auth status
```

### 2. Push the version bump

```powershell
cd C:\Users\wac\Desktop\claude-pulse
git push origin main
```

### 3. Create the release (with the installer attached)

```powershell
cd C:\Users\wac\Desktop\claude-pulse
gh release create v0.4.0 `
  --repo eyesofnydh/claude-pulse `
  --title "Watchwick 0.4.0" `
  --notes-file RELEASE-NOTES.md `
  "dist\Watchwick-Setup-0.4.0.exe"
```

(The ``` ` ``` at line ends is PowerShell's line-continuation. The `--notes-file` points to `RELEASE-NOTES.md`, created for you alongside this file. If you'd rather type the notes inline, replace `--notes-file RELEASE-NOTES.md` with `--notes "Watchwick 0.4.0 — see RELEASE-NOTES.md"`.)

Done — the release goes live at:
`https://github.com/eyesofnydh/claude-pulse/releases/tag/v0.4.0`

---

## Option B — No CLI, use the website

1. Push the commit (needs git credentials for the repo):

   ```powershell
   cd C:\Users\wac\Desktop\claude-pulse
   git push origin main
   ```

2. Go to **https://github.com/eyesofnydh/claude-pulse/releases/new**
3. **Choose a tag** → type `v0.4.0` → "Create new tag: v0.4.0 on publish"
4. **Release title:** `Watchwick 0.4.0`
5. **Description:** paste the contents of `RELEASE-NOTES.md`
6. **Attach binaries:** drag in `dist\Watchwick-Setup-0.4.0.exe`
7. Click **Publish release**

---

## Notes

- **Unsigned installer:** downloaders will see Windows SmartScreen ("More info → Run anyway") and maybe a brief antivirus flag. That's expected for an unsigned binary. The only real fix is a code-signing certificate (paid, ~$100–400/yr).
- **The update popup needs this release.** Once `v0.4.0` is published, anyone running an older Watchwick with the update check turned on will see the "update available" popup. Without a published release, the update check stays silent (correctly).
- **Re-running the build:** `build\venv\Scripts\python.exe windows\build.py` regenerates `dist\Watchwick\` and the installer.
- **Future releases:** bump the version in `package.json` + `.claude-plugin/plugin.json`, rebuild, commit, then repeat step 2–3 with the new `vX.Y.Z` tag.
