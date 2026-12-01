# -*- coding: utf-8 -*-
"""Kernel wrapper for MCP Control Plugin - loads abaqus_mcp_plugin.py on demand."""

import io
import os
import time
import __main__

MCP_HOME = os.path.abspath(
    os.path.expanduser(
        os.environ.get('ABAQUS_MCP_HOME', '').strip()
        or os.path.join(os.path.expanduser('~'), '.abaqus-mcp')
    )
)


def _ensure_loaded():
    if not hasattr(__main__, 'mcp_status'):
        os.environ['ABAQUS_MCP_HOME'] = MCP_HOME
        plugin_path = os.path.join(MCP_HOME, 'abaqus_mcp_plugin.py')
        with io.open(plugin_path, 'r', encoding='utf-8') as f:
            exec(compile(f.read(), plugin_path, 'exec'), __main__.__dict__)


def mcp_start():
    _ensure_loaded()
    return __main__.mcp_start()


def mcp_coop_loop():
    _ensure_loaded()
    return __main__.mcp_coop_loop()


def mcp_loop():
    _ensure_loaded()
    return __main__.mcp_loop()


def mcp_stop():
    _ensure_loaded()
    return __main__.mcp_stop()


def mcp_status():
    _ensure_loaded()
    return __main__.mcp_status()


def mcp_poll_gui(max_commands=20):
    """Process any pending MCP commands triggered by the GUI timer."""
    _ensure_loaded()
    __main__._mcp_running = True
    if not getattr(__main__, '_mcp_start_time', None):
        __main__._mcp_start_time = time.time()

    processed = 0
    for _ in range(max_commands):
        if not __main__.poll_once():
            break
        processed += 1

    if processed > 0:
        try:
            from abaqus import session
            session.processUpdates()
        except Exception:
            pass

    return processed
