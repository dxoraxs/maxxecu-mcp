# MaxxECU MCP

Use an AI assistant to analyze MaxxECU recordings, compare MTune calibrations and review changes before saving a copy. This local [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server works with Codex and other clients that support stdio.

**Start with saved files on macOS or Linux.** You can analyze logs and compare tunes without a vehicle, Wine or a running copy of MTune.

| What you want to know | Tools |
| --- | --- |
| How low did battery voltage drop during startup? When did sync return? | [`ecu_startup`](#startup-intake-cam-and-transmission-analysis) |
| How long was each VVT command, and how did the intake cam angle change? | [`vvt_analysis`](#startup-intake-cam-and-transmission-analysis) |
| How long did the transmission report a shift in progress? | [`shift_analysis`](#startup-intake-cam-and-transmission-analysis) |
| When did a channel cross a threshold? What did the other channels show? | [`ecu_logs`, `ecu_events`, `ecu_plot`](#internal-ecu-recordings) |
| Which settings or tables changed between two tunes? | [`tune`, `tune_diff`](#use-your-own-files) |
| Do two trigger logs share the same opening samples? | [`collect`, `trigger`, `scope`](#use-your-own-files) |

> [!WARNING]
> Each edit requires approval. [`edit_tune`](#approve-an-offline-edit) writes a new file and preserves the original. [`edit_window`](#enter-a-number-in-the-open-mtune-window-optional) is disabled by default. If enabled, entering a value in MTune can affect a connected ECU immediately.

[Quick start](#quick-start) · [Example requests](#example-requests) · [MTune on macOS](#optional-macos-features) · [Privacy](#privacy)

## Quick start

You'll need Git, [uv](https://docs.astral.sh/uv/getting-started/installation/), and Python 3.12 or later. The commands below work on macOS and Linux.

```sh
git clone https://github.com/dxoraxs/maxxecu-mcp.git
cd maxxecu-mcp
uv sync --locked
.venv/bin/python -m unittest
```

The test suite includes an end-to-end MCP exchange over stdio using synthetic data. To try the server without a vehicle, create two sample logs in a fresh checkout.

```sh
printf '100 0\n120 0\n' > data/demo-a.MaxxECU-triggerlog
printf '100 0\n120 0\n130 1\n' > data/demo-b.MaxxECU-triggerlog
```

### Connect your MCP client

Use the **stdio** transport. Your client starts the server automatically. Run `pwd` in the project directory and replace `/absolute/path/maxxecu-mcp` in both paths below with the result.

#### Codex (`config.toml`)

```toml
[mcp_servers.maxxecu]
command = "/absolute/path/maxxecu-mcp/.venv/bin/python"
args = ["/absolute/path/maxxecu-mcp/server.py"]
```

#### Clients that use JSON

```json
{
  "mcpServers": {
    "maxxecu": {
      "command": "/absolute/path/maxxecu-mcp/.venv/bin/python",
      "args": ["/absolute/path/maxxecu-mcp/server.py"]
    }
  }
}
```

### Try the sample logs

Open a new client session and ask your assistant to compare the files.

> Call `collect` and compare demo-a with demo-b. Show only the rows in the second file that follow the shared prefix.

The first two rows match. Calling `trigger` on `demo-b.MaxxECU-triggerlog` with `start=2` returns the pair `[130, 1]`. A shared prefix alone does not prove that both recordings came from the same sensor.

## Example requests

After adding your files, try one of these requests in your MCP client.

**Compare two starts**

> Use the two most recently modified internal ECU logs. For each start, show minimum battery voltage, time below 8 V and time to regain sync. Include the filenames and flag missing channels or incomplete windows.

**Inspect a VVT pulse**

> Find the longest positive duty pulse on intake cam 1 in the latest recording. Plot duty, both intake cam positions and RPM from 500 ms before the pulse to 500 ms after it. Flag any gaps in the timestamps.

**Review a calibration change**

> Compare original.MaxxECU-save with revised.MaxxECU-save. List the old and new values for changed settings, then show the changed VVT tables. Leave both files untouched.

## Use your own files

Copy recordings, tunes, or screenshots into `data/`. To use a different directory, set `MAXXECU_DIR` to its absolute path in the MCP server's environment.

The server scans only the top level of that directory and skips symbolic links. Use the filenames returned by `collect`. Each file can be up to 16 MB.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `collect` | `{"terms":["CamPos","VVT"]}` | Lists files and compares the initial rows of the eight most recent trigger logs. With `terms`, also searches the most recently modified tune. |
| `tune` | `{"file":"demo.MaxxECU-save"}` | Without `terms`, returns the number of settings per first word of the name and the table names, to survey a large tune before searching. |
| `tune` | `{"file":"demo.MaxxECU-save","terms":["Lambda"]}` | Returns settings and XML tables whose names contain a search term, ignoring case. |
| `tune_diff` | `{"before":"demo.MaxxECU-save","after":"demo-edited.MaxxECU-save"}` | Lists added and removed names, changed setting values and changed table names. Compares setting text and serialized table XML, including formatting. Excludes scripts and file metadata. |
| `edit_tune` | `{"file":"demo.MaxxECU-save","changes":[{"name":"Demo","expected":"7","value":"8"}]}` | Requests one approval to save up to ten numeric changes in `demo-edited.MaxxECU-save`. |
| `trigger` | `{"file":"demo-b.MaxxECU-triggerlog","start":0,"count":100}` | Returns raw integer pairs. Row numbers start at zero. Each request can return up to 1,000 rows. |
| `scope` | `{"file":"home.png"}` | Returns a saved PNG, such as a HOME signal trace. |
| `live_window` | `{}` | Captures the MTune window on macOS. Available only after the helpers are built and the client is restarted. |
| `sample_panel` | `{"count":3,"interval":1}` | Captures 2–6 frames of the lower panel on macOS, with local timestamps and a 0.5–3 second pause between frames. Available only on macOS after the helpers are built and the client is restarted. |

Trigger logs must contain two integers per row, with up to 100,000 rows and 128 bytes per row. The `high8` and `low24` fields split the first word into its upper 8 and lower 24 bits. This interpretation is preliminary. The server does not map those bits to angles or channels.

## Internal ECU recordings

Call `ecu_logs` without arguments for the latest downloaded recording by file modification time. Use the returned filename and exact channel names for follow-up calls. The server reads LZ4 `.maxxlog` files and MTune `.MaxxECU-Zip-log` archives containing one such file. It skips PC-only archives during automatic selection. CSV and PC `.MaxxECU-Log` files are unsupported.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `ecu_logs` | `{"logs":["a.maxxlog","b.maxxlog"],"channels":["RPM [61]"],"limits":{"RPM [61]":[0,3000]}}` | Whole-recording statistics for up to four files, count of out-of-range samples and first occurrence. |
| `ecu_logs` | `{"channels":["Intake cam 1 position [188]"],"ignore":{"Intake cam 1 position [188]":[999.9]}}` | Statistics that skip listed sentinel values (up to eight per channel) and report `ignored_samples`. |
| `ecu_logs` | `{"channels":["RPM [61]"],"start":0,"count":100}` | Scaled values and elapsed milliseconds for up to eight channels and 1,000 samples, starting at a zero-based index. |
| `ecu_events` | `{"channel":"Battery voltage [21]","condition":"lt","threshold":8,"channels":["RPM [61]"],"logs":["a.maxxlog","b.maxxlog"]}` | Compares contiguous runs below a threshold in up to four files. Use `gt` for above, `eq` for equality or `ne` for inequality. |
| `ecu_plot` | `{"file":"a.maxxlog","channels":["RPM [61]"],"start_ms":0,"end_ms":1000}` | PNG with up to six channels on a shared time axis. |

`ecu_logs` reports the average sampling frequency (`effective_hz`) and longest interval (`max_interval_ms`). Check these and the clock source before interpreting short pulses.

`ecu_events` measures each run from the first matching sample to the first nonmatching timestamp. At the end of a file it stops at the last timestamp. Boundary flags identify potentially incomplete events. The estimate assumes each sample holds until the next, including across gaps. Each channel includes the run minimum and maximum and the adjacent samples outside it. Use `offset` and `limit` (default 10, maximum 50) to page through each file. Counts and summed milliseconds cover the entire recording.

The decoder targets the observed MTune binary layout (signed 16-bit samples, per-channel multiplier). It accumulates `Log Timestamp [498]` deltas after the first sample or estimates elapsed time from the archive's LogRate in seconds. Check the returned clock field. Statistics include sentinel values (such as 999.9 on cam position channels) unless they are listed in `ignore`: pass `{"channels":["Intake cam 1 position [188]"],"ignore":{"Intake cam 1 position [188]":[999.9]}}` to exclude up to eight scaled values per channel from `min`, `max`, `mean` and limit counts. The channel then reports `ignored_samples`, and the window returned by `count` stays raw. User-supplied limits flag samples for review and do not establish a fault. Decoded recordings are limited to 32 MB, 512 channels and one million samples per channel. Add `"logs_only":true` to a source to restrict it to recording files.

### Startup, intake cam and transmission analysis

All three tools read saved recordings only. Pass up to four file keys in `logs` or omit it for the latest file. Use `ecu_logs` to check channel names and time resolution first. Missing required channels cause an error.

| Tool | Example arguments | Measurement |
|---|---|---|
| `ecu_startup` | `{"threshold_v":8,"offset":0}` | Up to 20 zero-to-positive RPM transitions from the offset, minimum voltage, time below threshold and up to 20 sync losses per window. |
| `vvt_analysis` | `{"bank":1,"change_deg":1,"offset":0,"min_duty":0}` | First 10 intake cam duty pulses above `min_duty` from the offset, signed peak deviation and delay to the first absolute deviation reaching the threshold. |
| `shift_analysis` | `{"status":"Shift Status","gear":"Gear","idle":0,"offset":0}` | First 10 non-idle intervals from the offset, observed gears immediately before and after, and pause since the previous interval. Substitute recorded channel names and the known idle code. |

Startup uses `RPM [61]` and `Battery voltage [21]`. Windows extend up to two seconds before and one second after the transition, bounded by adjacent runs. A transition can be a dropout or failed start. With `In Sync [38]`, the tool times each 1-to-0 transition until the next 1 in the window and samples `Last sync error [40]` at the loss if available. Missing sync data and unobserved recoveries return null. The voltage threshold is a query parameter. `offset` skips that many transitions while `total` still counts all of them.

`vvt_analysis` treats duty above `min_duty` (default 0) as a pulse and stops observing at the next such pulse. Raise it when the controller holds a constant duty, otherwise the whole recording is one pulse.

VVT pairs `Intake cam 1 ctrl duty [192]` with `Intake cam 1 position [188]` or `Intake cam 2 ctrl duty [194]` with `Intake cam 2 position [190]`. The baseline is the sample immediately before the pulse. Observation ends 500 ms after the command, at the next pulse or at the end of the recording, whichever comes first. A missing baseline yields null deviations. Raw angle jumps, invalid readings or noise can cross the threshold. A crossing alone does not establish mechanical movement.

Shift analysis groups consecutive non-idle codes into one interval. Use a status channel with a single idle code and a separate observed gear channel. Add up to six context channels in `channels`. Status duration does not establish physical shift time. Check boundary flags before comparing durations.

## Additional sources

Set `MAXXECU_SOURCES` to a JSON object to read tunes and trigger logs from other directories. PNGs in those directories require an explicit filename prefix. Use the full key from `collect`, such as `downloads/demo.MaxxECU-save`. Edited copies always go to `MAXXECU_DIR` or the default `data/` directory.

```toml
# In [mcp_servers.maxxecu.env]
MAXXECU_SOURCES = '{"downloads":{"path":"~/Downloads","png":["trigger_oscilloscope"]},"archive":{"path":"~/Documents/MaxxECU","deduplicate":"downloads"}}'
MAXXECU_TUNE_PREFIX = "demo"
MAXXECU_TERMS = '["CamPos", "VVT"]'
```

In this example the archive skips identical files with the same name already listed under downloads. The optional prefix limits automatic tune selection by `collect`. The default terms apply when no search terms are supplied.

Inside a bb thread, the attachments of the current thread (`~/.bb/thread-storage/<thread>/Attachments`) are added automatically under the name `thread`, including all PNGs, when the client passes `BB_THREAD_ID` to the server. A source you define yourself named `thread` takes priority. Invalid JSON in `MAXXECU_SOURCES` or `MAXXECU_TERMS` stops the server with a message that names the variable.

## Approve an offline edit

Use `tune` to get the exact setting name and current value. Pass `changes`, a list of one to ten objects, each with the exact `name`, the current value as `expected` and the new number as `value`, all strings. Names must not repeat. All changes go into one copy under one approval: the batch is applied entirely or not at all, and if any change does not match the tune, no dialog appears and no file is saved. Only unique numeric `ECUSettingsItem` entries are editable. Tables and text are read-only.

The confirmation dialog appears on the **computer running the server**. It shows every proposed change and both filenames. The message and buttons appear in Russian when the primary language is Russian, and in English otherwise. macOS uses the first preferred system language. Linux uses the server process's language settings.

<img src="docs/edit-confirmation.png" width="420" alt="macOS confirmation dialog showing the Demo setting changing from 7 to 8 in a new copy, with Cancel and Allow buttons">

The screenshot shows an example with one change; the layout of the lines can differ from the current dialog text.

Choose **Allow** to save the copy. Cancel is the default. If you cancel, wait 60 seconds, or the dialog cannot open, no file is saved. The optional bb workflow below also accepts a verified one-time reply. macOS uses its built-in dialog. Linux requires a graphical session and Zenity at `/usr/bin/zenity`.

The server checks the source again after approval and refuses to replace an existing copy. To change more settings afterwards, use the returned filename as the next input. The newest copy can become the default tune searched by `collect`.

The server does not check ECU-specific ranges or compatibility. Review the copy offline in MTune before using it.

### One-time approval in bb

For a local Codex session in bb, add `env_vars = ["BB_THREAD_ID", "BB_CLI"]` to `[mcp_servers.maxxecu]` and restart the session. This allows the server to read recent prompts and events from its own bb thread to verify approval.

1. Ask the assistant to propose a change. It calls `edit_tune` (one proposal with one or several changes) or `edit_window` (one field) with `preview=true` and ends its reply with the exact proposal returned by the tool. No write occurs.
2. Check the target and values. Reply **Меняй** as a standalone message within five minutes to approve that specific proposal without the system dialog. For MTune input, this reply also confirms the engine is stopped. Never approve if the engine is running.
3. The assistant calls the same tool with identical arguments and `preview=false`. Only the first matching call can use that reply. A new preview replaces the old one.

If the server cannot verify the proposal, reply or thread, the normal dialog is still required. A restart clears pending proposals. File contents and window field identity are checked again before writing.

## Optional macOS features

Tested with MTune 1.162.1 running under Wine. Install MTune, Wine, and any required drivers separately. Build the helpers from source on your Mac.

### Window capture

Install Xcode Command Line Tools. In macOS Privacy & Security settings, grant screen recording permission to the app that launches the MCP server. Open MTune, keep its window visible, and run these commands from the project root.

```sh
swiftc Window.swift -o window-id
swiftc Channels.swift -o channels
./window-id
```

`live_window` and `sample_panel` appear only on macOS after the helpers are built (`window-id` for `live_window`, plus `channels` for `sample_panel`) and the client is restarted.

If the helper finds MTune, `./window-id` prints its numeric window ID. If capture fails, check the permission and restore the window if it is minimized. The server never falls back to capturing the entire desktop.

The lower panel depends on the selected tab. Screenshots show only the values visible at capture time. The pause between frames excludes processing time. Use the original recordings to measure pulse durations.

### Read visible text through Wine

This feature requires a C# compiler in the same Wine prefix that runs MTune. Adjust the paths below to match your installation.

```sh
export MAXXECU_WINE="$HOME/Applications/Wine MTune.app/Contents/Resources/wine/bin/wine"
export WINEPREFIX="$HOME/.wine-mtune"
"$MAXXECU_WINE" "$WINEPREFIX/drive_c/windows/Microsoft.NET/Framework/v4.0.30319/csc.exe" /nologo ReadMTune.cs
```

Set `MAXXECU_WINE` and `WINEPREFIX` in your client's MCP server environment as well. For Codex, add the following section to `config.toml`. Omit `MAXXECU_DIR` to keep using `data/`.

```toml
[mcp_servers.maxxecu.env]
MAXXECU_WINE = "/absolute/path/to/wine"
WINEPREFIX = "/absolute/path/to/wine-prefix"
MAXXECU_DIR = "/absolute/path/to/diagnostics"
```

The `collect` result now includes visible window text. If the window is unavailable, check `errors.window`. To re-read the window after a change in MTune without the file list, call `window_text`. Use `live_window` for charts and labels that Wine cannot read.

### Download from MTune under Wine

Run the [Wine setup commands](#read-visible-text-through-wine) above first. The download helper expects English MTune 1.162.1 with the default Wine installation and grid layout. Compile it in the same Wine prefix as MTune.

```sh
"$MAXXECU_WINE" "$WINEPREFIX/drive_c/windows/Microsoft.NET/Framework/v4.0.30319/csc.exe" /nologo /main:MTuneDownload /out:MTuneDownload.exe ReadMTune.cs Fields.cs Download.cs
```

Configure `MAXXECU_WINE`, `WINEPREFIX` and a source named `ecu` in the MCP environment. Merge this entry with existing sources, adjusting the prefix if needed.

```toml
MAXXECU_SOURCES = '{"ecu":{"path":"~/.wine-mtune/drive_c/Program Files (x86)/MaxxECU MTune","logs_only":true}}'
```

Restart the MCP client after changing the environment. The server registers `download_log` only when `MAXXECU_WINE` is set and the `ecu` source has `logs_only` enabled.

Leave MTune connected on **ECU Logging settings** with the download dialog closed. Call `download_log()` once. Leave the window alone while the helper opens a fresh list, selects the first row (normally newest) and saves to the MTune installation directory. The helper checks the dialog, grid dimensions and filename. It never confirms overwrite prompts. MTune may open its viewer after download.

Use the exact returned key with `ecu_logs(logs=[file])`. A `pending` result means the archive is still unverified. Wait for the transfer and retry reading that file only. On error, inspect MTune before requesting another download. The operation does not change logging settings or remove records.

### Enter a number in the open MTune window (optional)

Use this only with the engine stopped. The server cannot verify RPM, engine state or ECU-specific ranges. Prefer an offline session. If connected, treat every edit as potentially immediate.

Build the separate helper in the same Wine prefix as above.

```sh
"$MAXXECU_WINE" "$WINEPREFIX/drive_c/windows/Microsoft.NET/Framework/v4.0.30319/csc.exe" /nologo /main:MTuneFields /out:MTuneFields.exe ReadMTune.cs Fields.cs
```

Set `MAXXECU_WINDOW_EDIT = "1"` alongside `MAXXECU_WINE` in the MCP environment and restart the MCP client. Allow at least 120 seconds for tool calls that require user input.

1. Open the desired page yourself. Call `window_fields` to list visible numeric text boxes with a group and a unique row label. Tables and dropdowns are unsupported.
2. Call `edit_window` with the returned `id` as `field_id`, the exact displayed number as `expected`, and the new number as `value`. Both numbers are strings. Check the page, group, units, connection status and values in the proposal or confirmation dialog.
3. Approve only if the engine is stopped and the change is intended. The helper checks the field identity and old value again before entering text. It does not switch tabs, press Enter or issue a save command.

The result verifies only the text displayed in the field. Check MTune yourself to determine whether it accepted or applied the change. After an error, inspect the field before making another request. Never retry automatically. Approval is enforced by the MCP server. Do not give untrusted clients direct shell access to the Wine helper.

## Updating an existing installation

From the repository directory, update the checkout and its Python environment.

```sh
git pull --ff-only
uv sync --locked
.venv/bin/python -m unittest
```

Rebuild any optional helpers you use if their source files changed. Restart the MCP server in your client and refresh its tool list. If an existing chat still shows older tools, open a new session and check that the configured Python interpreter and `server.py` both point to the updated checkout.

## Privacy

The server runs locally over stdin and stdout. Your MCP client may send tool results, including screenshots and tune settings, to your AI provider. Use a dedicated directory containing only files you are willing to share. Every PNG in that directory is available through `scope`.

For file-only use, skip the optional helpers and leave `MAXXECU_WINE` unset.

Keep real tunes, serial numbers, and screenshots containing personal information out of public issues. When reporting a bug, include your MTune version, operating system, tool name, and a minimal anonymized example.

## Project status

This is an independent project. MaxxECU and MTune belong to their respective owners. See the [MaxxECU file format documentation](https://www.maxxecu.com/webhelp/mtune-file_formats.html) for details.
