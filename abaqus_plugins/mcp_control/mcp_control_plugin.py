# -*- coding: utf-8 -*-
"""
MCP Control Plugin v4.1 - Non-blocking FOX GUI Timer + GUI menu controls.

Polls the MCP commands directory from the Abaqus/CAE FOX GUI event loop
without blocking the UI, and wakes the kernel via sendCommand() only when
command files are waiting.
"""

from abaqusGui import *
from abaqusConstants import ALL
import io
import json
import os
import time
import traceback
from datetime import datetime


MCP_HOME = os.path.abspath(
    os.path.expanduser(
        os.environ.get('ABAQUS_MCP_HOME', '').strip()
        or os.path.join(os.path.expanduser('~'), '.abaqus-mcp')
    )
)
COMMANDS_DIR = os.path.join(MCP_HOME, 'commands')
RESULTS_DIR = os.path.join(MCP_HOME, 'results')
STATUS_FILE = os.path.join(MCP_HOME, 'status.json')
STOP_FILE = os.path.join(MCP_HOME, 'stop.flag')
LOG_FILE = os.path.join(MCP_HOME, 'mcp.log')
GUI_ERR_FILE = os.path.join(MCP_HOME, 'gui_error.txt')
PLUGIN_VERSION = '4.1.0'
PLUGIN_DIR = os.path.dirname(os.path.abspath(__file__))
KERNEL_PATH_INIT = 'import sys; (%r in sys.path) or sys.path.insert(0, %r)' % (PLUGIN_DIR, PLUGIN_DIR)


class McpGuiPoller(FXObject):
    """FOX Toolkit timer target that dispatches pending MCP commands to kernel."""

    ID_POLL = 1001
    ID_START_GUI_TIMER = 1002
    ID_STOP_ALL = 1003
    ID_STATUS = 1004

    def __init__(self, interval_ms=150):
        FXObject.__init__(self)
        FXMAPFUNC(self, SEL_TIMEOUT, self.ID_POLL, McpGuiPoller.onTimeout)
        FXMAPFUNC(self, SEL_COMMAND, self.ID_START_GUI_TIMER, McpGuiPoller.onCmdStart)
        FXMAPFUNC(self, SEL_COMMAND, self.ID_STOP_ALL, McpGuiPoller.onCmdStop)
        FXMAPFUNC(self, SEL_COMMAND, self.ID_STATUS, McpGuiPoller.onCmdStatus)

        self._interval_ms = int(interval_ms)
        self._running = False
        self._timer = None
        self._dispatching = False
        self._start_time = 0.0
        self._last_status_time = 0.0
        self._dispatched_count = 0

    def _log(self, level, msg):
        """Append a log entry to mcp.log (best-effort)."""
        try:
            if not os.path.exists(MCP_HOME):
                os.makedirs(MCP_HOME)
            ts = datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            with io.open(LOG_FILE, 'a', encoding='utf-8') as f:
                f.write('[%s] %s: %s\n' % (ts, level, msg))
        except Exception:
            pass

    def _log_gui_error(self, msg):
        """Record GUI-side exceptions and tracebacks to gui_error.txt."""
        try:
            if not os.path.exists(MCP_HOME):
                os.makedirs(MCP_HOME)
            with io.open(GUI_ERR_FILE, 'w', encoding='utf-8') as f:
                f.write(str(msg) + '\n\n')
                f.write(traceback.format_exc())
        except Exception:
            pass

    def _write_status(self, status, message):
        """Atomically write status.json matching abaqus_mcp_plugin schema."""
        payload = {
            'status': status,
            'message': message,
            'version': PLUGIN_VERSION,
            'timestamp': time.time(),
            'datetime': datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
            'pid': os.getpid(),
            'mcp_home': MCP_HOME,
        }
        tmp_file = STATUS_FILE + '.gui.tmp'
        try:
            if not os.path.exists(MCP_HOME):
                os.makedirs(MCP_HOME)
            with io.open(tmp_file, 'w', encoding='utf-8') as f:
                json.dump(payload, f, indent=2)
            for _ in range(5):
                try:
                    os.replace(tmp_file, STATUS_FILE)
                    return
                except Exception:
                    time.sleep(0.02)
            with io.open(STATUS_FILE, 'w', encoding='utf-8') as f:
                json.dump(payload, f, indent=2)
            try:
                os.remove(tmp_file)
            except Exception:
                pass
        except Exception:
            pass

    def _has_pending_commands(self):
        """Return True when at least one command JSON file awaits processing."""
        try:
            if not os.path.isdir(COMMANDS_DIR):
                return False
            for name in os.listdir(COMMANDS_DIR):
                if name.endswith('.json'):
                    return True
            return False
        except Exception:
            return False

    def start(self, initial_delay_ms=None):
        """Start the non-blocking FOX GUI timeout loop."""
        if os.path.exists(STOP_FILE):
            try:
                os.remove(STOP_FILE)
            except Exception:
                pass

        for d in (COMMANDS_DIR, RESULTS_DIR):
            if not os.path.exists(d):
                os.makedirs(d)

        if self._running and self._timer is not None:
            self._write_status('running', 'Polling active (GUI timer)')
            return True

        self._running = True
        self._start_time = time.time()
        self._last_status_time = 0.0
        self._dispatched_count = 0

        self._write_status('running', 'Polling active (GUI timer)')
        self._log('INFO', 'Started in GUI timer mode (non-blocking)')

        delay = int(initial_delay_ms) if initial_delay_ms is not None else self._interval_ms
        self._timer = getAFXApp().addTimeout(delay, self, self.ID_POLL)
        return True

    def stop(self):
        """Stop the FOX GUI timeout loop."""
        self._running = False
        if self._timer is not None:
            try:
                getAFXApp().removeTimeout(self._timer)
            except Exception:
                pass
            self._timer = None
        self._write_status('stopped', 'Polling stopped')
        self._log('INFO', 'GUI timer stopped')

    def onTimeout(self, sender, sel, ptr):
        """FOX SEL_TIMEOUT handler: check stop.flag, heartbeat, and pending commands."""
        self._timer = None
        if not self._running:
            return 1

        try:
            if os.path.exists(STOP_FILE):
                try:
                    os.remove(STOP_FILE)
                except Exception:
                    pass
                self.stop()
                return 1

            now = time.time()
            if now - self._last_status_time >= 2.0:
                uptime = int(now - self._start_time) if self._start_time else 0
                self._write_status(
                    'running',
                    'Polling active (GUI timer) | dispatches=%d uptime=%ds'
                    % (self._dispatched_count, uptime),
                )
                self._last_status_time = now

            if (
                self._has_pending_commands()
                and not self._dispatching
                and not getAFXApp().isLocked()
            ):
                self._dispatching = True
                try:
                    sendCommand(
                        KERNEL_PATH_INIT + '; import mcp_control_kernel; mcp_control_kernel.mcp_poll_gui()',
                        False,
                        False,
                    )
                    self._dispatched_count += 1
                finally:
                    self._dispatching = False
        except Exception as e:
            self._log('ERROR', 'GUI timer onTimeout: ' + str(e))
            self._log_gui_error('GUI timer onTimeout: ' + str(e))
        finally:
            if self._running and self._timer is None:
                self._timer = getAFXApp().addTimeout(self._interval_ms, self, self.ID_POLL)

        return 1

    def onCmdStart(self, sender, sel, ptr):
        """Menu handler for Start MCP (GUI Timer - Recommended)."""
        self.start()
        try:
            if not getAFXApp().isLocked():
                sendCommand(
                    "print('MCP: GUI timer active (non-blocking, GUI stays responsive)')",
                    False,
                    False,
                )
        except Exception:
            pass
        return 1

    def onCmdStop(self, sender, sel, ptr):
        """Menu handler for Stop MCP."""
        self.stop()
        try:
            if not getAFXApp().isLocked():
                sendCommand(
                    KERNEL_PATH_INIT + '; import mcp_control_kernel; mcp_control_kernel.mcp_stop()',
                    False,
                    False,
                )
        except Exception:
            pass
        return 1

    def onCmdStatus(self, sender, sel, ptr):
        """Menu handler for MCP Status."""
        try:
            if not getAFXApp().isLocked():
                sendCommand(
                    KERNEL_PATH_INIT
                    + "; import mcp_control_kernel; mcp_control_kernel.mcp_status(); "
                    "print('GUI Timer running: %s (dispatches=%d)')"
                    % (self._running, self._dispatched_count),
                    False,
                    False,
                )
        except Exception:
            pass
        return 1


# Keep a module-level reference so Python GC never destroys the FXObject target.
_mcp_gui_poller = McpGuiPoller(interval_ms=150)

toolset = getAFXApp().getAFXMainWindow().getPluginToolset()

toolset.registerGuiMenuButton(
    buttonText='MCP|Start MCP (GUI Timer - Recommended)',
    object=_mcp_gui_poller,
    messageId=McpGuiPoller.ID_START_GUI_TIMER,
    icon=None,
    kernelInitString=KERNEL_PATH_INIT + '; import mcp_control_kernel; mcp_control_kernel._ensure_loaded()',
    applicableModules=ALL,
    version='4.1',
    author='MCP Plugin',
    description='Non-blocking FOX GUI timer: 100% responsive GUI, wakes kernel only when MCP commands arrive',
    helpUrl='',
)

toolset.registerKernelMenuButton(
    buttonText='MCP|Start MCP (Cooperative)',
    moduleName='mcp_control_kernel',
    functionName='mcp_coop_loop()',
    icon=None,
    applicableModules=ALL,
    version='4.1',
    author='MCP Plugin',
    description='Start MCP in cooperative loop mode',
    helpUrl='',
)

toolset.registerKernelMenuButton(
    buttonText='MCP|Start MCP (Blocking)',
    moduleName='mcp_control_kernel',
    functionName='mcp_loop()',
    icon=None,
    applicableModules=ALL,
    version='4.1',
    author='MCP Plugin',
    description='Start MCP in blocking mode',
    helpUrl='',
)

toolset.registerGuiMenuButton(
    buttonText='MCP|Stop MCP',
    object=_mcp_gui_poller,
    messageId=McpGuiPoller.ID_STOP_ALL,
    icon=None,
    kernelInitString='',
    applicableModules=ALL,
    version='4.1',
    author='MCP Plugin',
    description='Stop MCP GUI timer and kernel loops',
    helpUrl='',
)

toolset.registerGuiMenuButton(
    buttonText='MCP|MCP Status',
    object=_mcp_gui_poller,
    messageId=McpGuiPoller.ID_STATUS,
    icon=None,
    kernelInitString=KERNEL_PATH_INIT + '; import mcp_control_kernel; mcp_control_kernel._ensure_loaded()',
    applicableModules=ALL,
    version='4.1',
    author='MCP Plugin',
    description='Print current MCP status to console',
    helpUrl='',
)

try:
    _mcp_gui_poller.start(initial_delay_ms=1500)
except Exception as _exc:
    _mcp_gui_poller._log_gui_error('Auto-start failed: ' + str(_exc))
