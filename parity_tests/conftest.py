"""Pytest fixtures for parity tests.

Runs two toy apps (Python + JS) behind Selenium Grid and provides
WebDriver instances pointing at each.
"""

from __future__ import annotations

import functools
import http.server
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest
import uvicorn
from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.common.keys import Keys
from selenium.webdriver.firefox.options import Options
from selenium.webdriver.support.ui import WebDriverWait

from .dom_snapshot import inject_snapshot_fn


def get_last_state(driver) -> dict | None:
    return driver.execute_script(
        "var log = window._stateLog || [];"
        "return log.length ? log[log.length - 1] : null;"
    )

PARITY_DIR = Path(__file__).parent
PYTHON_TOY_PORT = 19876
JS_TOY_PORT = 19877


# ---------------------------------------------------------------------------
# Selenium Grid (Docker)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def selenium_service():
    """Start Selenium Grid via docker-compose, yield URL, tear down."""
    docker_compose_file = PARITY_DIR / "docker-compose.yml"
    project_name = "triewubi-parity"
    compose_cmd_base = [
        "docker-compose", "-f", str(docker_compose_file), "-p", project_name,
    ]

    driver_mode = os.environ.get("SELENIUM_DRIVER", "headless")
    pause_after = driver_mode == "debug"

    print("\nStarting Selenium Grid (Firefox)", file=sys.stderr)
    if pause_after:
        print("Debug mode: browser stays open at http://localhost:7900", file=sys.stderr)

    subprocess.run(compose_cmd_base + ["up", "-d"], check=True)

    selenium_url = "http://localhost:4444"
    max_wait = 60
    start = time.time()
    while time.time() - start < max_wait:
        try:
            result = subprocess.run(
                compose_cmd_base + [
                    "exec", "-T", "selenium-firefox",
                    "curl", "-f", "http://localhost:4444/wd/hub/status",
                ],
                capture_output=True, timeout=5,
            )
            if result.returncode == 0:
                print("Selenium Grid ready", file=sys.stderr)
                break
        except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
            pass
        time.sleep(1)
    else:
        subprocess.run(compose_cmd_base + ["down", "-v"], check=False)
        raise RuntimeError(f"Selenium Grid not ready within {max_wait}s")

    yield selenium_url

    if pause_after:
        print("\nTests complete. Browser open at http://localhost:7900", file=sys.stderr)
        print("Press Enter to tear down...", file=sys.stderr)
        input()

    subprocess.run(compose_cmd_base + ["down", "-v"], check=False)


# ---------------------------------------------------------------------------
# Toy Python server (FastAPI + uvicorn in daemon thread)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def python_toy_server():
    """Start the Python toy app, yield its base URL."""
    from .toy_python.app import app

    config = uvicorn.Config(app, host="127.0.0.1", port=PYTHON_TOY_PORT, log_level="error")
    srv = uvicorn.Server(config)
    thread = threading.Thread(target=srv.run, daemon=True)
    thread.start()

    import httpx
    base = f"http://127.0.0.1:{PYTHON_TOY_PORT}"
    for _ in range(60):
        try:
            r = httpx.get(f"{base}/health", timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.ConnectError:
            pass
        time.sleep(0.25)
    else:
        pytest.fail("Python toy server did not start in time")

    print(f"Python toy server at {base}", file=sys.stderr)
    yield base
    srv.should_exit = True


# ---------------------------------------------------------------------------
# Toy JS server (stdlib http.server in daemon thread)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def js_toy_server():
    """Serve toy_js/ via stdlib HTTP server, yield its base URL."""
    directory = str(PARITY_DIR / "toy_js")
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=directory)
    httpd = http.server.HTTPServer(("127.0.0.1", JS_TOY_PORT), handler)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()

    base = f"http://127.0.0.1:{JS_TOY_PORT}"
    for _ in range(30):
        try:
            import httpx
            r = httpx.get(base, timeout=0.5)
            if r.status_code == 200:
                break
        except httpx.ConnectError:
            pass
        time.sleep(0.1)
    else:
        pytest.fail("JS toy server did not start in time")

    print(f"JS toy server at {base}", file=sys.stderr)
    yield base
    httpd.shutdown()


# ---------------------------------------------------------------------------
# WebDriver instances
# ---------------------------------------------------------------------------


def _make_driver(selenium_url: str, app_url: str) -> webdriver.Remote:
    """Create a Remote WebDriver and navigate to the app URL."""
    options = Options()
    driver = webdriver.Remote(
        command_executor=f"{selenium_url}/wd/hub",
        options=options,
    )
    driver.implicitly_wait(5)
    # Docker container reaches host via host.docker.internal
    docker_url = app_url.replace("127.0.0.1", "host.docker.internal")
    driver.get(docker_url)
    inject_snapshot_fn(driver)
    return driver


@pytest.fixture(scope="module")
def python_driver(selenium_service, python_toy_server):
    driver = _make_driver(selenium_service, python_toy_server)
    yield driver
    driver.quit()


@pytest.fixture(scope="module")
def js_driver(selenium_service, js_toy_server):
    driver = _make_driver(selenium_service, js_toy_server)
    yield driver
    driver.quit()


# ---------------------------------------------------------------------------
# Console capture (autouse, adapted from pdlens)
# ---------------------------------------------------------------------------

_CONSOLE_CAPTURE_JS = """
if (!window._consoleHooked) {
    window._consoleHooked = true;
    window._testLogs = window._testLogs || [];
    ['log', 'warn', 'error', 'info', 'debug'].forEach(function(method) {
        var old = console[method];
        console[method] = function() {
            var message = Array.from(arguments).map(function(arg) {
                if (typeof arg === 'object') {
                    try { return JSON.stringify(arg); } catch(e) { return String(arg); }
                }
                return String(arg);
            }).join(' ');
            window._testLogs.push({ level: method, message: message });
            old.apply(console, arguments);
        };
    });
}
"""


@pytest.fixture(autouse=True)
def capture_browser_console(request):
    """Print browser console logs on test failure."""
    drivers = []
    for name in ("python_driver", "js_driver"):
        if name in request.fixturenames:
            drivers.append((name, request.getfixturevalue(name)))

    for _, drv in drivers:
        try:
            drv.execute_script(_CONSOLE_CAPTURE_JS)
        except Exception:
            pass

    yield

    rep = getattr(request.node, "rep_call", None)
    if rep is not None and rep.failed:
        for label, drv in drivers:
            try:
                logs = drv.execute_script("return window._testLogs || [];")
                if logs:
                    print(f"\n{'='*60}", file=sys.stderr)
                    print(f"Console ({label} - {request.node.name})", file=sys.stderr)
                    print(f"{'='*60}", file=sys.stderr)
                    for entry in logs:
                        print(f"  [{entry['level'].upper()}] {entry['message']}", file=sys.stderr)
            except Exception:
                pass


@pytest.hookimpl(tryfirst=True, hookwrapper=True)
def pytest_runtest_makereport(item, call):
    """Store test result on item for console capture fixture."""
    outcome = yield
    rep = outcome.get_result()
    setattr(item, f"rep_{rep.when}", rep)


# ---------------------------------------------------------------------------
# send_keys helper
# ---------------------------------------------------------------------------

KEY_MAP = {
    "backspace": Keys.BACKSPACE,
    "space": Keys.SPACE,
}


def send_keys(driver, keystrokes: list[str]) -> None:
    """Send keystrokes to the page body and wait for render to settle.

    Each meaningful keystroke (a-z, backspace, space-with-buffer) triggers
    exactly one render, so we know the expected final render-seq.
    """
    if not keystrokes:
        return

    body = driver.find_element(By.TAG_NAME, "body")
    seq_before = int(driver.execute_script(
        "return document.getElementById('app').dataset.renderSeq"
    ))

    # Count how many keystrokes actually trigger a render.
    # All keys in our test vocabulary trigger a render (a-z, backspace, space)
    # except: space on empty buffer is a no-op in the JS toy but still renders.
    # To keep it simple, we count all keystrokes as renders — both apps render
    # on every keystroke that reaches the handler.
    render_count = len(keystrokes)

    for key in keystrokes:
        mapped = KEY_MAP.get(key, key)
        body.send_keys(mapped)

    expected_seq = seq_before + render_count

    def _render_settled(d):
        current = int(d.execute_script(
            "return document.getElementById('app').dataset.renderSeq"
        ))
        return current >= expected_seq

    WebDriverWait(driver, 5).until(_render_settled)
    # Small extra settle time for the WS round-trip case
    time.sleep(0.05)
