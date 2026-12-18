# MaxxECU MCP

A local [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) server that lets an AI assistant search saved MaxxECU MTune settings, compare trigger logs, and capture the MTune window on macOS.

> **Read-only.** The server does not connect to the ECU over USB or CAN, change calibrations, or start recording. You can analyze saved files without a vehicle or a running copy of MTune.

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

## Use your own files

Copy recordings, tunes, or screenshots into `data/`. To use a different directory, set `MAXXECU_DIR` to its absolute path in the MCP server's environment.

The server scans only the top level of that directory and skips symbolic links. Use the filenames returned by `collect`. Each file can be up to 16 MB.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `collect` | `{"terms":["CamPos","VVT"]}` | Lists files and compares the initial rows of the eight most recent trigger logs. With `terms`, also searches the most recently modified tune. |
| `tune` | `{"file":"demo.MaxxECU-save","terms":["Lambda"]}` | Returns settings and XML tables whose names contain a search term, ignoring case. |
| `trigger` | `{"file":"demo-b.MaxxECU-triggerlog","start":0,"count":100}` | Returns raw integer pairs. Row numbers start at zero. Each request can return up to 1,000 rows. |
| `scope` | `{"file":"home.png"}` | Returns a saved PNG, such as a HOME signal trace. |
| `live_window` | `{}` | Captures the MTune window on macOS. |
| `sample_panel` | `{"count":3,"interval":1}` | Captures 2–6 frames of the lower panel on macOS, with local timestamps and a 0.5–3 second pause between frames. |

Trigger logs must contain two integers per row, with up to 100,000 rows and 128 bytes per row. The `high8` and `low24` fields split the first word into its upper 8 and lower 24 bits. This interpretation is preliminary. The server does not map those bits to angles or channels.

Standard `.maxxlog` files, archives, and CSV files are currently unsupported.

## Optional macOS features

Tested with MTune 1.162.1 running under Wine. Install MTune, Wine, and any required drivers separately. Build the helpers from source on your Mac.

### Window capture

Install Xcode Command Line Tools. In macOS Privacy & Security settings, grant screen recording permission to the app that launches the MCP server. Open MTune, keep its window visible, and run these commands from the project root.

```sh
swiftc Window.swift -o window-id
swiftc Channels.swift -o channels
./window-id
```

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

The `collect` result now includes visible window text. If the window is unavailable, check `errors.window`. Use `live_window` for charts and labels that Wine cannot read.

## Privacy

The server runs locally over stdin and stdout. Your MCP client may send tool results, including screenshots and tune settings, to your AI provider. Use a dedicated directory containing only files you are willing to share. Every PNG in that directory is available through `scope`.

For file-only use, skip the optional helpers and leave `MAXXECU_WINE` unset.

Keep real tunes, serial numbers, and screenshots containing personal information out of public issues. When reporting a bug, include your MTune version, operating system, tool name, and a minimal anonymized example.

## Project status

This is an independent project. MaxxECU and MTune belong to their respective owners. See the [MaxxECU file format documentation](https://www.maxxecu.com/webhelp/mtune-file_formats.html) for details.
