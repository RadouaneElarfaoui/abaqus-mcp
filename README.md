# Abaqus MCP Server & Plugin (v4.1)

An enhanced **Model Context Protocol (MCP)** server and **Abaqus/CAE** plugin (forked and upgraded from [`Cai-aa/abaqus-mcp`](https://github.com/Cai-aa/abaqus-mcp)) that enables AI assistants and any MCP-compatible client (Antigravity, Cursor, Claude Desktop, etc.) to inspect, script, solve, and visualize Abaqus/CAE simulations through a **non-blocking FOX GUI timer** and file-based IPC.

---

## Architecture

```text
┌───────────────────┐  MCP (stdio)   ┌───────────────┐  File IPC   ┌──────────────────────────────────────┐
│    MCP Client     │ ─────────────> │ mcp_server.py │ ──────────> │            Abaqus/CAE                │
│ (Antigravity,     │ <───────────── │  (FastMCP)    │ <────────── │  1. FOX GUI Timer (McpGuiPoller)     │
│  Cursor, Claude)  │                └───────────────┘             │     polls commands/ every 150ms      │
└───────────────────┘                       │                      │  2. Wakes kernel via sendCommand()   │
                                      commands/*.json ──>          │     only when commands are waiting   │
                                      results/*.json  <──          │  3. mcp_control_kernel.py drains     │
                                      status.json     <── (2s)     │     queue & calls abaqus_mcp_plugin  │
                                                                   └──────────────────────────────────────┘
```

Because Abaqus/CAE's FOX Toolkit GUI and Python kernel do not tolerate arbitrary background threads touching `mdb`/`session` on many Windows and Abaqus builds, **v4.1** drives polling from the FOX GUI event loop (`getAFXApp().addTimeout`) and executes commands safely on the main kernel thread via `sendCommand()` only when command files are pending and `not getAFXApp().isLocked()`.

---

## What Changed (v4.0 → v4.1)

Compared to upstream v4.0 (`Cai-aa/abaqus-mcp`), this repository adds the following improvements:

1. **Non-Blocking FOX GUI Timer (`abaqus_plugins/mcp_control/mcp_control_plugin.py`)**
   - Added `McpGuiPoller(FXObject)` using FOX `SEL_TIMEOUT` (`150 ms` interval).
   - Keeps the Abaqus/CAE UI **100% responsive** while listening for MCP commands—without spawning unstable background threads or blocking the CAE console.
   - Dispatches work to the kernel via `sendCommand()` only when `.json` files exist in `commands/` and `not getAFXApp().isLocked()`.
   - Automatically starts `1.5 s` after Abaqus/CAE initializes (`_mcp_gui_poller.start(initial_delay_ms=1500)`).

2. **On-Demand Kernel Wrapper (`abaqus_plugins/mcp_control/mcp_control_kernel.py`)**
   - Added a dedicated kernel-side bridge with lazy loading (`_ensure_loaded()`) of `abaqus_mcp_plugin.py` into `__main__`.
   - Added `mcp_poll_gui(max_commands=20)` to drain batched commands cleanly and call `session.processUpdates()` after execution so viewport changes render immediately.

3. **Enhanced `Plug-ins → MCP` Menu & Unified Control**
   - `Start MCP (GUI Timer - Recommended)` — non-blocking FOX GUI timer (auto-started on launch).
   - `Start MCP (Cooperative)` — cooperative kernel loop (`mcp_coop_loop()`).
   - `Start MCP (Blocking)` — blocking kernel loop (`mcp_loop()`).
   - `Stop MCP` — stops both the GUI timer (`McpGuiPoller.stop()`) and kernel loops (`mcp_stop()`).
   - `MCP Status` — prints both kernel status (`mcp_status()`) and GUI timer state (`_running`, `dispatches`).

4. **Atomic Heartbeat, `stop.flag` Support & GUI Error Logging**
   - `McpGuiPoller` atomically writes `status.json` every `2 s` (`version: "4.1.0"`, `pid`, `mcp_home`, `dispatches`, `uptime`).
   - Supports external shutdown via `stop.flag` / `stop_mcp.py`.
   - Captures GUI-side tracebacks in `gui_error.txt` for easier troubleshooting.

5. **Hardened Startup Hook (`abaqus_v6.env.example`)**
   - Updated `onCaeStartup()` to explicitly export `ABAQUS_MCP_HOME` (defaulting to `~/.abaqus-mcp`) and load `abaqus_mcp_plugin.py` using `io.open(..., encoding='utf-8')` and `compile(..., 'exec')` for reliable Abaqus Python compatibility.

6. **Portable Paths, `.venv` Isolation & Repository Cleanup**
   - Removed hardcoded user paths from `.mcp.json`, `mcp_control_plugin.py`, and `mcp_control_kernel.py`.
   - Updated `.gitignore` to ignore `.venv/`, `venv/`, `gui_error.txt`, and `status.json.gui.tmp`, and removed the previously tracked `gui_error.txt`.

---

## Capabilities & Possibilities

### Exposed MCP Tools (`mcp_server.py`)

| Tool | Parameters | Description |
| :--- | :--- | :--- |
| `check_abaqus_connection` | — | Reads `status.json` and runs a `ping` round-trip (`10 s` timeout) to confirm Abaqus/CAE is alive and responsive. |
| `execute_script` | `script: str` | Runs arbitrary Python in the Abaqus/CAE kernel with `mdb` and `session` in scope; captures `print()` output and full tracebacks on error. |
| `get_model_info` | — | Returns JSON metadata for all models in `mdb.models` (`parts`, `materials`, `steps`, `assemblies`, `loads`, `bcs`, `interactions`), `working_directory`, and `viewports`. |
| `list_jobs` | — | Lists all jobs in `mdb.jobs` with `status`, `type`, `model`, `description`, `numCpus`, `numDomains`, and `memory`. |
| `submit_job` | `job_name: str` | Submits an existing job (`consistencyChecking=False`), waits for completion (`600 s` MCP timeout), and returns its final status. |
| `get_odb_info` | `odb_path: str` | Opens an `.odb` file read-only (`openOdb(..., readOnly=True)`) and returns steps (`number`, `totalTime`, `frames`), `parts`, `instances`, and `sectionCategories`. |
| `get_viewport_image` | `viewport_name: str = ""`, `image_format: str = "PNG"` | Captures an Abaqus viewport (`PNG`, `SVG`, or `TIFF`/`TIF`) and returns a `data:<mime>;base64,...` image URI. |
| `ping` | — | Sends a quick health check to the Abaqus plugin and returns `pong (v...)`. |

### Exposed MCP Resource

| URI | Description |
| :--- | :--- |
| `abaqus://status` | Real-time JSON snapshot of `status.json` (`status`, `message`, `version`, `timestamp`, `datetime`, `pid`, `mcp_home`). |

### What You Can Automate with This MCP

- **Parametric CAD & Part Modeling**: Sketch profiles, extrude/revolve/sweep 3D parts, create partitions, datum planes, and sets via `execute_script`.
- **Materials, Sections & Assembly**: Define elastic/plastic/thermal materials, assign homogeneous/composite sections, instance parts, and apply tie/contact interactions.
- **Boundary Conditions, Loads & Meshing**: Seed parts, assign element types (`C3D8R`, `S4R`, `CPS4R`, etc.), generate meshes, and verify element quality.
- **Job Orchestration & Solver Monitoring**: Inspect existing models/jobs (`get_model_info`, `list_jobs`), submit analyses (`submit_job`), and check job completion.
- **Post-Processing & ODB Inspection**: Query `.odb` metadata (`get_odb_info`) or run custom `odbAccess` extraction scripts (stresses, displacements, reaction forces, nodal paths) via `execute_script`.
- **Visual Feedback Loop**: Capture the live Abaqus/CAE viewport (`get_viewport_image`) in PNG/SVG/TIFF so an AI assistant can inspect geometry, mesh, boundary conditions, or deformed contour plots.

### Polling Modes Comparison

| Mode | Trigger | GUI Responsive | Recommended Use |
| :--- | :--- | :--- | :--- |
| **GUI Timer (v4.1)** | Auto-starts on CAE launch, or `Plug-ins → MCP → Start MCP (GUI Timer - Recommended)` | **Yes (100%)** | **Default for all interactive sessions** |
| **Cooperative** | `mcp_coop_loop()` or menu | Mostly yes | Fallback if FOX timer is unavailable |
| **Blocking** | `mcp_loop()` or menu | No (blocks console) | Headless / dedicated batch console |
| **Background Thread** | `mcp_start()` | Depends on Abaqus build | Experimental (unstable on some builds) |

---

## Installation Guide

### Prerequisites

- **Abaqus/CAE** (tested on Abaqus 2024 on Windows; compatible with Linux/macOS Abaqus builds)
- **Python 3.10+** (external environment for running `mcp_server.py`)
- [`mcp`](https://pypi.org/project/mcp/) Python package (`FastMCP`)

### Step 1: Clone the Repository

Clone into `~/.abaqus-mcp` (recommended default path):

```powershell
# Windows (PowerShell)
git clone https://github.com/RadouaneElarfaoui/abaqus-mcp.git "$env:USERPROFILE\.abaqus-mcp"
```

```bash
# Linux / macOS
git clone https://github.com/RadouaneElarfaoui/abaqus-mcp.git ~/.abaqus-mcp
```

### Step 2: Create a Virtual Environment & Install Dependencies

```powershell
# Windows (PowerShell)
cd "$env:USERPROFILE\.abaqus-mcp"
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install mcp
```

```bash
# Linux / macOS
cd ~/.abaqus-mcp
python3 -m venv .venv
./.venv/bin/python -m pip install --upgrade pip
./.venv/bin/python -m pip install mcp
```

*(Alternatively, with `uv`: `uv venv .venv && uv pip install --python .venv mcp`.)*

### Step 3: Install the Abaqus GUI Control Plugin (`mcp_control`)

Copy `abaqus_plugins/mcp_control` into your Abaqus user plugins directory (`~/abaqus_plugins/mcp_control`):

```powershell
# Windows (PowerShell)
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\abaqus_plugins" | Out-Null
Copy-Item -Recurse -Force "$env:USERPROFILE\.abaqus-mcp\abaqus_plugins\mcp_control" "$env:USERPROFILE\abaqus_plugins\mcp_control"
```

```bash
# Linux / macOS
mkdir -p ~/abaqus_plugins
cp -r ~/.abaqus-mcp/abaqus_plugins/mcp_control ~/abaqus_plugins/mcp_control
```

> [!NOTE]
> `mcp_control_plugin.py` and `mcp_control_kernel.py` resolve `MCP_HOME` from the `ABAQUS_MCP_HOME` environment variable first, falling back to `~/.abaqus-mcp`. If you install the repository in a custom directory, set `ABAQUS_MCP_HOME` before starting Abaqus/CAE.

### Step 4: (Optional) Enable Auto-Load via `abaqus_v6.env`

Copy `abaqus_v6.env.example` to your home directory as `abaqus_v6.env` so `abaqus_mcp_plugin.py` and `ABAQUS_MCP_HOME` are initialized automatically when Abaqus/CAE starts:

```powershell
# Windows (PowerShell)
Copy-Item "$env:USERPROFILE\.abaqus-mcp\abaqus_v6.env.example" "$env:USERPROFILE\abaqus_v6.env"
```

```bash
# Linux / macOS
cp ~/.abaqus-mcp/abaqus_v6.env.example ~/abaqus_v6.env
```

### Step 5: Configure Your MCP Client

#### Antigravity (`~/.gemini/config/mcp_config.json`)

```json
{
  "mcpServers": {
    "abaqus-mcp-server": {
      "command": "C:/Users/YourUsername/.abaqus-mcp/.venv/Scripts/python.exe",
      "args": [
        "C:/Users/YourUsername/.abaqus-mcp/mcp_server.py"
      ],
      "env": {
        "ABAQUS_MCP_HOME": "C:/Users/YourUsername/.abaqus-mcp"
      }
    }
  }
}
```

#### Cursor / Claude Desktop (`.mcp.json`)

See [`.mcp.json`](.mcp.json) in the repository root. On Linux/macOS, point `"command"` to `/home/YourUsername/.abaqus-mcp/.venv/bin/python` and `"args"` to `["/home/YourUsername/.abaqus-mcp/mcp_server.py"]`.

### Step 6: Verify Installation

1. Launch **Abaqus/CAE**. Within `1.5 s`, the GUI timer starts automatically.
2. In Abaqus/CAE, check `Plug-ins → MCP → MCP Status` to verify both the kernel plugin and GUI timer are active.
3. From your AI assistant / MCP client, call `check_abaqus_connection` or `ping` — it should report `Connected to Abaqus MCP`.

---

## Usage & Manual Controls

### From the Abaqus/CAE Menu

Navigate to `Plug-ins → MCP`:
- `Start MCP (GUI Timer - Recommended)` — starts/restarts the non-blocking FOX GUI timer.
- `Start MCP (Cooperative)` — starts the cooperative kernel loop.
- `Start MCP (Blocking)` — starts the blocking kernel loop.
- `Stop MCP` — stops both GUI timer and kernel polling.
- `MCP Status` — prints kernel and GUI timer status to the Abaqus/CAE console.

### From the Abaqus Kernel Console or External Shell

```python
mcp_status()   # Print current kernel MCP status
mcp_stop()     # Stop active polling
```

To stop polling externally from PowerShell / bash:

```powershell
python "$env:USERPROFILE\.abaqus-mcp\stop_mcp.py"
```

---

## File-Based IPC Protocol

External tools can also communicate directly without an MCP client by dropping JSON command files into `~/.abaqus-mcp/commands/`:

```python
import json, os, time

command = {
    'id': 'my_command',
    'type': 'execute_script',
    'script': 'print("Hello from Abaqus!")',
    'timestamp': time.time(),
}

cmd_path = os.path.expanduser('~/.abaqus-mcp/commands/cmd_my_command.json')
with open(cmd_path, 'w') as f:
    json.dump(command, f)
```

The plugin writes the response to `~/.abaqus-mcp/results/my_command.json`.

| Command `type` | Parameters | Description |
| :--- | :--- | :--- |
| `execute_script` | `script` (str) | Execute Python script in Abaqus kernel |
| `get_model_info` | — | Return models, parts, materials, steps, loads, BCs, interactions, viewports |
| `list_jobs` | — | List all jobs in `mdb.jobs` |
| `submit_job` | `job_name` (str) | Submit job and wait for completion |
| `get_odb_info` | `odb_path` (str) | Read ODB metadata (read-only) |
| `get_viewport_image` | `viewport_name`, `format` | Capture viewport screenshot (`PNG`, `SVG`, `TIFF`) |
| `ping` | — | Health check returning `pong` and plugin version |
| `stop` | — | Create `stop.flag` to stop polling |

---

## Directory Structure

```text
~/.abaqus-mcp/
├── mcp_server.py                              # FastMCP server (runs in .venv)
├── abaqus_mcp_plugin.py                       # Abaqus kernel command dispatcher (v4.0.0)
├── stop_mcp.py                                # External stop-signal helper
├── abaqus_v6.env.example                      # Auto-load template for ~/abaqus_v6.env
├── .mcp.json                                  # Sample MCP client configuration
├── abaqus_plugins/
│   └── mcp_control/
│       ├── __init__.py
│       ├── mcp_control_plugin.py              # FOX GUI timer + Plug-ins menu (v4.1.0)
│       └── mcp_control_kernel.py              # On-demand kernel wrapper & batch poller
├── tests/
│   └── test_viewport_image.py                 # Viewport export & IPC regression tests
├── commands/                                  # Runtime: incoming command JSON files
├── results/                                   # Runtime: outgoing result JSON files
├── scripts/                                   # Runtime: temporary executed scripts
├── screenshots/                               # Runtime: temporary viewport exports
├── status.json                                # Runtime: atomic heartbeat (every 2s)
└── mcp.log                                    # Runtime: operation log
```

---

## Development Tests

Run the unit test suite (mocks the Abaqus API in an isolated temporary `ABAQUS_MCP_HOME` — no Abaqus license required):

```powershell
# Windows
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

```bash
# Linux / macOS
./.venv/bin/python -m unittest discover -s tests -v
```

---

## Troubleshooting

- **MCP client reports timeout / plugin not responding**:
  - Check `~/.abaqus-mcp/status.json` — `timestamp` should update roughly every `2 s` when the GUI timer is running.
  - Check `~/.abaqus-mcp/mcp.log` and `~/.abaqus-mcp/gui_error.txt`.
  - In Abaqus/CAE, click `Plug-ins → MCP → Start MCP (GUI Timer - Recommended)`.
- **Abaqus uses a different home directory (e.g., network drive)**:
  - Set `ABAQUS_MCP_HOME` explicitly in `~/abaqus_v6.env` and in your MCP client's `env` block so both sides point to the exact same directory.
- **`Plug-ins → MCP` menu does not appear**:
  - Verify `~/abaqus_plugins/mcp_control/` contains `__init__.py`, `mcp_control_plugin.py`, and `mcp_control_kernel.py`, then restart Abaqus/CAE.
- **Commands time out after 2 minutes**:
  - Stale commands older than `120 s` are automatically cleaned up by `abaqus_mcp_plugin.py`.

---

## Credits & License

- Built on top of [`Cai-aa/abaqus-mcp`](https://github.com/Cai-aa/abaqus-mcp) (v4.0).
- Enhanced to **v4.1** with the non-blocking FOX GUI timer architecture, kernel wrapper, and updated documentation.
- Released under the **MIT License** — see [`LICENSE`](LICENSE).
