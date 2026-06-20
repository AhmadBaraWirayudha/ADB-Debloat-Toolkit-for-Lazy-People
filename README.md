# ADB Debloat & Lightening Toolkit

> **v1.1 update:** `apply` now re-runs the decision tree against your device's live state
> at execution time instead of trusting the verdict text stored in the CSV. Practically,
> this closes two real gaps from v1.0: hand-editing a row's verdict in the file (or in
> Excel) no longer has any effect, and a CSV from an older scan/different device is
> handled safely (packages no longer installed are skipped with a clear note) rather than
> blindly trusted. Also fixed: a failure-detection bug where a failed `pm uninstall` could
> be logged as a success, a CSV-reading bug triggered by Excel's UTF-8 BOM, and a couple of
> interface bugs in the HTML tool (typing into one tweak's box could get wiped by clicking
> + on an unrelated one; a stale "Added" badge could stick to the wrong row after importing
> a new CSV). Full details at the bottom of this file.

Two files that work together:

- **`adb_debloat_analyzer.py`** — connects to your phone via ADB, pulls every installed
  package, figures out what each one is, runs it through a decision tree, and writes a CSV
  telling you whether it's safe to remove.
- **`performance_toolkit.html`** — open it in any browser. Import that CSV and click **+** on
  the packages you want gone, plus any of 13 verified ADB performance/lightness settings, and
  it builds you a ready-to-run script.

Nothing in either file changes anything on your phone by itself. You always review the CSV
and the generated script before anything runs.

## Why not just "search Google for each package"?

Scraping live Google results for hundreds of packages in a loop isn't reliable, is slow, and
violates Google's Terms of Service. Instead, the script ships with (and can refresh) the
**Universal Android Debloater NG** database — a community-maintained catalogue of ~5,300
Android system/OEM packages, each with a real description and a removal-safety rating, built
by Android enthusiasts over several years.

- Project: github.com/Universal-Debloater-Alliance/universal-android-debloater-next-generation
- License: GPL-3.0. This toolkit bundles a snapshot of their data file with attribution; run
  with `--update-db` to pull the latest copy directly from their repo instead.

For the handful of packages that aren't catalogued anywhere, the CSV includes a one-click
Google search link so you can check it yourself in a few seconds — that's the "search Google"
step, just not automated against Google's wishes.

## Requirements

1. **Python 3.8+** (no extra packages — standard library only).
2. **ADB** on your PATH — part of [Android platform-tools](https://developer.android.com/tools/releases/platform-tools).
3. On the phone: **Settings → About phone → tap Build number 7 times** to unlock Developer
   Options, then **Settings → Developer options → USB debugging → on**.
4. Plug the phone in via USB and accept the "Allow USB debugging?" prompt on the screen.

## Quick start

```bash
# 1. Sanity-check everything works without touching your phone
python3 adb_debloat_analyzer.py --self-test

# 2. Analyze your actual phone
python3 adb_debloat_analyzer.py scan

# 3. Open performance_toolkit.html in a browser, import the CSV it just made,
#    click + on whatever you want to remove/tweak, download the script.

# 4. Review the downloaded script in a text editor. Then run it (macOS/Linux):
chmod +x adb_build_station.sh && ./adb_build_station.sh
#    ...or on Windows, just double-click adb_build_station.bat
```

Want the analyzer to act directly instead of going through the HTML tool?

```bash
python3 adb_debloat_analyzer.py apply --csv adb_package_report_*.csv --dry-run   # preview first
python3 adb_debloat_analyzer.py apply --csv adb_package_report_*.csv            # then for real
```

`apply` only reads the **Package Name** column from the CSV — everything else (the verdict,
the command, whether it's still even installed) is re-derived fresh from the device and the
database at the moment you run it, not trusted from the file. In practice this means:
deleting a row to keep that package is fully respected; hand-editing a verdict in the file
does nothing; and a CSV from an older scan, or a different device, is handled safely
(packages no longer present are skipped with an explanation instead of failing oddly).

It walks through every remaining eligible row one at a time, shows you the description, and
asks `Proceed? [y/N/q]` before touching anything. Useful flags: `--dry-run` to see exactly
what would happen with zero risk, `-y`/`--yes` to skip the prompts once you trust the output,
and `--include-caution` to also act on rows currently re-classified as **Caution** (always
via *disable*, never *uninstall*, regardless of what flags you pass).

## The decision tree

```
1. Is the package on the short hard-coded "never touch" safety list?
       -> NO  (core OS / connectivity component, always blocked)

2. Is it a normal user-installed app (lives in /data/app, not /system)?
       -> YES (just a regular app — remove it like any other)

3. Is it in the community database?
       Recommended -> YES      community-confirmed safe
       Advanced     -> CAUTION removable, but disable rather than uninstall
       Expert       -> CAUTION higher risk — read the description first
       Unsafe       -> NO      can break the OS or cause a boot loop

4. Not catalogued — does the name match a known risky core-Android pattern
   (systemui, telephony, providers, networkstack, ...)?
       -> NO / CAUTION (treated conservatively)

5. Otherwise:
       -> UNKNOWN (manual check recommended — link provided in the CSV)
```

`Yes` means uninstall is reasonable. `Caution` always maps to **disable** (`pm disable-user`)
rather than uninstall, because it's fully reversible with one command
(`pm enable --user 0 <package>`), whereas uninstalling a system package is harder to undo on
some devices.

## CSV columns

| Column | Meaning |
|---|---|
| Package Name | The package ID, e.g. `com.facebook.appmanager` |
| App Type | `System` or `User-Installed` |
| Status | `Enabled` or `Disabled` (current state on your phone) |
| Installed Via | Installer package, e.g. `com.android.vending` (Play Store), or "Preinstalled / Unknown" |
| Source | Database category (Google / OEM / AOSP / Misc / Carrier / Core OS) |
| What It Does | Description, from the community database or a heuristic note |
| Can Be Uninstalled? | `Yes` / `Caution` / `No` / `Unknown` — the decision tree's verdict |
| Recommended Action | `Uninstall` / `Disable` / `Do Not Remove` / `Research First` |
| Why / Risk Notes | The reasoning behind the verdict, plus any dependency info |
| Suggested ADB Command | Ready-to-paste command (blank for No/Unknown) |
| Manual Lookup Link | Google search link, only filled in for Unknown rows |

## The 13 performance tweaks in the HTML tool

All verified against Android documentation or long-standing AOSP behavior before being
included — a lot of "ADB performance tweak" lists circulating online include settings keys
that simply don't exist (`gpu_turbo`, `fps_boost`, and similar are not real Android settings).

| Category | Tweak | Risk |
|---|---|---|
| Animation Speed | Disable window / transition / animator-duration animations | Low |
| Background Behavior | "Don't keep activities" (kill apps instantly when backgrounded) | Medium |
| Background Behavior | Stop one app running in the background (`appops ... RUN_IN_BACKGROUND ignore`) | Low |
| Background Behavior | Force-stop an app right now | Low |
| Storage & Cache | Trim every app's cache (`pm trim-caches`) | Low |
| Storage & Cache | Clear cache for one app | Low |
| Radios | Wi-Fi off / Mobile data off | Low |
| Radios | Stop background Wi-Fi scanning used for location | Low |
| Haptics & Sound | Disable haptic feedback / UI sound effects | Low |

Every reversible tweak's "undo" command is automatically added as a comment at the bottom of
any script you generate.

## Safety notes

- **Disabling is reversible in one command; uninstalling a system package may not always be**
  (depends on the device/OEM). When in doubt, disable first and live with it for a day or two
  before uninstalling.
- **Reboot after making changes** and use your phone normally for a bit before doing another
  batch — that way, if something breaks, you know which batch caused it.
- The `Caution` and `Unknown` tiers exist because no database is perfect and OEMs change
  package names constantly. Read the description before acting on those.
- The community database snapshot bundled in the script has a date printed in its own source
  comments; pass `--update-db` to fetch the latest version from GitHub before scanning.
- This tool only acts on the phone connected via `adb` — it never sends your package list,
  CSV, or any phone data anywhere. `--update-db` is the only network call the script makes,
  and it only downloads (never uploads anything).

## v1.1 changelog (debugging pass)

Found by deliberately re-reviewing the v1.0 code adversarially rather than just re-confirming
it worked, then verified with a mock `adb` and a headless DOM test before shipping.

**`adb_debloat_analyzer.py`**
- `apply` re-derives each package's verdict live (device + database) instead of trusting the
  CSV's verdict column. v1.0 only blocked the ~18 packages on the hard-coded safety list from
  a hand-edited escalation; anything classified "Unsafe" purely by the community database
  wasn't actually protected at this layer. Also fixes CSV staleness (a different device, or
  packages already removed since the scan) by checking what's actually installed right now.
- Fixed a failure-detection bug: `pm uninstall` can return exit code 0 while printing
  `Failure [...]` as its own result text. v1.0 only checked the exit code, so this could be
  logged as a success. Now checked explicitly.
- Fixed a CSV-reading bug: opening the report in Excel and re-saving (the expected way to
  remove rows you want to keep) can add a UTF-8 BOM on Windows, which silently broke every
  row's "Package Name" lookup under plain `utf-8` decoding. Now reads with `utf-8-sig`.
- Added a `subprocess.TimeoutExpired` handler — a hanging/flaky USB connection previously
  crashed with a raw traceback instead of a clean error.
- `--system-only` and `--user-only` together used to silently produce zero results; they're
  now a proper mutually-exclusive argparse group.
- `scan` now warns explicitly if it finds 0 packages instead of writing an empty CSV quietly.
- A "Caution" package that's already disabled no longer re-suggests the same disable command.
- Added `--dry-run` to `apply`, and an upfront list of everything queued before the per-item
  prompts start.

**`performance_toolkit.html`**
- Adding or removing a tweak used to fully re-render the tweaks panel, which destroyed and
  recreated every input field — so typing a package name into one tweak's box, then clicking
  + on a *different*, unrelated tweak, silently erased what you'd typed. Fixed by updating
  just the one button that changed instead of the whole panel.
- Bloat-row cart entries were keyed by table row position, not package name. Import a new CSV
  and whatever package landed in the same row index as a previous selection would incorrectly
  inherit its "Added" badge. Fixed by keying on the package name itself.
- Added format validation before trusting anything into the generated script: a package name
  typed into a templated tweak must actually look like `com.example.app`, and a command
  imported from the CSV must match the exact shape this toolkit generates. Either one failing
  validation is rejected with an explanation instead of silently flowing into a script you
  might run.
- A CSV missing the expected "Package Name" column now shows a clear error instead of
  silently importing a table of blank rows.

## v1.2 changelog (surpass-potential pass)

**`adb_debloat_analyzer.py`**

- **Cross-package dependency awareness** — before you ran the tool, it had no idea that removing `com.huawei.hwvoipservice` might break `com.huawei.meetime`, even if both were in your report. Now `scan` builds a reverse-dependency map from the community database (cross-referencing every installed package's `dep` and `req` fields against what's actually on *this* device), appends a `⚠ DEP-WARNING` note to any package that other installed packages depend on, and `apply` shows that warning interactively before asking you to confirm. The topo sort in `apply` also ensures dependents are always removed *before* the packages they depend on, so you never accidentally remove a shared library while the thing that uses it is still present.

- **Device fingerprinting** — `scan` now reads `ro.product.model`, `ro.product.brand`, `ro.build.version.release`, `ro.build.version.sdk`, and `ro.build.display.id` from the device and stamps them into the CSV as a `#ADBKIT:{…}` metadata row before the headers. When you later run `apply`, it reads that metadata and compares it against the currently-connected device — if the model, Android version, or serial don't match, you get a clear warning before anything runs. Applying one phone's removal list to a different phone was a silent footgun before; now it's flagged immediately.

- **Auto-generated undo script** — after every `apply` run a `adb_undo_TIMESTAMP.sh` file is written alongside the log, containing the exact reversal command for every package that was successfully changed (`pm enable` for disabled packages, `cmd package install-existing` for uninstalled ones). One command to undo the whole batch.

- **Install partition detection** — the CSV now includes an `Install Partition` column (`System-Priv`, `System`, `Vendor`, `Product`, `System-Ext`, `ODM`, `User`) derived from the install path. `System-Priv` packages have elevated OS privileges and are riskier; `Vendor`/`Product`/`ODM` packages are OEM customisation layers and are usually safe bloat. The summary also calls out `System-Priv` packages rated `Yes` for extra scrutiny.

- **Smarter CSV sort** — packages are now sorted within each verdict tier by source category first (OEM/Carrier/Misc — the ones most worth removing — before AOSP/Google), then alphabetically. The most impactful removals appear at the top of each group.

- **Scan progress bar** — a `[████░░░░] 47/200` progress bar prints inline during classification so a large scan no longer looks frozen.

- **Richer summary** — the post-scan summary now shows device model/Android version, dependency-warning count, and a callout if any `System-Priv` packages are rated `Yes`.

**`performance_toolkit.html`**

- **Device info banner** — when the imported CSV contains a `#ADBKIT:` metadata row (from `adb_debloat_analyzer.py v1.2+`), a banner appears above the package table showing the device model, Android version, SDK level, and scan date, so you always know which phone the report belongs to.

- **Summary stats bar** — after importing a CSV, a bar shows `N Safe to remove | N Caution | N Blocked | N Unknown` with colour-coded chips, giving an instant read on the report without scrolling through hundreds of rows.

- **Bulk-add buttons** — `+ Add All Safe` adds every `Yes`-verdict row with one click (command-validated before adding, same as the individual + button). `+ Add All Caution` does the same for `Caution` rows. `+ All Low-Risk` in the tweaks panel adds every low-risk non-package-specific tweak at once. These are the primary answer to "completely automate" — scanning a phone and removing everything safe no longer requires clicking 80 individual buttons.

- **Live search / filter** — a filter input above the package table narrows rows in real-time by package name or description as you type. Essential for navigating a real report with 200+ packages.

- **`Install Partition` column displayed** — partition labels from the new CSV column are shown as small tags next to each package name, so you can see at a glance whether something is in `/vendor`, `/product`, or `/system/priv-app` without opening the raw CSV.
