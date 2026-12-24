"""Drive an isolated local Chromium process over its private DevTools pipe."""

import asyncio
import base64
import json
import os
import shutil
import tempfile
from pathlib import Path

PAGES = Path(__file__).resolve().parents[1] / "backend/miniwob-plusplus"


def chrome_binary():
    choices = [
        "google-chrome",
        "chromium",
        "chromium-browser",
        "google-chrome-stable",
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
    ]
    for name in [os.environ["CHROME_BIN"]] if os.getenv("CHROME_BIN") else choices:
        if path := shutil.which(name):
            return path
    raise FileNotFoundError("Set CHROME_BIN to an installed Chrome or Chromium executable")


class Browser:
    """A single page with serialized CDP requests and no listening debugger port."""

    def __init__(self):
        self.session = None
        self.counter = 0
        self.events = []
        self.lock = asyncio.Lock()

    async def __aenter__(self):
        if os.name != "posix":
            raise RuntimeError("The local Chrome pipe requires macOS or Linux")
        executable = chrome_binary()
        self.profile = tempfile.TemporaryDirectory()
        self.process = None
        try:
            # Chrome reads file descriptor 3 and writes file descriptor 4.
            self.process = await asyncio.create_subprocess_exec(
                "/bin/sh",
                "-c",
                'exec "$@" 3<&0 4>&1 </dev/null >/dev/null',
                "chrome",
                executable,
                "--remote-debugging-pipe",
                "--headless",
                "--disable-background-networking",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-sync",
                "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE localhost",
                "--user-data-dir=" + self.profile.name,
                "about:blank",
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=None if os.getenv("CHROME_VERBOSE") else asyncio.subprocess.DEVNULL,
                limit=32 * 1024 * 1024,
            )
            target = await self.send("Target.createTarget", url="about:blank")
            attached = await self.send("Target.attachToTarget", targetId=target["targetId"], flatten=True)
            self.session = attached["sessionId"]
            await self.send("Page.enable")
            await self.send("Runtime.enable")
            await self.send("Network.enable")
            await self.send("Network.setBlockedURLs", urls=["http://*", "https://*", "ws://*", "wss://*"])
            await self.send(
                "Emulation.setDeviceMetricsOverride", width=400, height=400, deviceScaleFactor=1, mobile=False
            )
            return self
        except BaseException:
            await self.close()
            raise

    async def __aexit__(self, *_):
        await self.close()

    async def close(self):
        proc = self.process
        try:
            if proc and proc.returncode is None:
                proc.stdin.close()
                try:
                    await asyncio.wait_for(proc.wait(), 3)
                except asyncio.TimeoutError:
                    proc.kill()
                    await proc.wait()
        finally:
            self.profile.cleanup()

    async def send(self, method, **params):
        async with self.lock:
            return await asyncio.wait_for(self._exchange(method, params), 15)

    async def _exchange(self, method, params):
        self.counter += 1
        command = {"id": self.counter, "method": method, "params": params}
        if self.session:
            command["sessionId"] = self.session
        self.process.stdin.write(json.dumps(command).encode() + b"\0")
        await self.process.stdin.drain()
        while True:
            raw = await self.process.stdout.readuntil(b"\0")
            message = json.loads(raw[:-1])
            if message.get("id") == self.counter:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message["result"]
            if message.get("method") in (
                "Runtime.exceptionThrown",
                "Network.requestWillBeSent",
                "Network.loadingFailed",
            ):
                self.events.append(message)

    async def eval_js(self, expression):
        reply = await self.send(
            "Runtime.evaluate", expression=expression, returnByValue=True, awaitPromise=True
        )
        if "exceptionDetails" in reply:
            raise RuntimeError(reply["exceptionDetails"].get("text", "JavaScript error"))
        return reply["result"].get("value")

    async def open(self, task, seed=0):
        if Path(task).name != task or not task.endswith(".html"):
            raise ValueError("Expected a task filename")
        url = (PAGES / "miniwob" / task).as_uri() + f"?seed={int(seed)}"
        self.events.clear()
        nav = await self.send("Page.navigate", url=url)
        if "errorText" in nav:
            raise RuntimeError(nav["errorText"])
        return await asyncio.wait_for(self._wait_ready(url), 10)

    async def _wait_ready(self, url):
        while True:
            if await self.eval_js(
                f"location.href === {json.dumps(url)} && document.readyState === 'complete' && document.documentElement.dataset.ready === 'true' && window.WOB_TASK_READY"
            ):
                return await self.eval_js("core.getUtterance()")
            errors = [
                e["params"]["exceptionDetails"]
                for e in self.events
                if e["method"] == "Runtime.exceptionThrown"
            ]
            if errors:
                raise RuntimeError(errors[0].get("exception", {}).get("description", errors[0]["text"]))
            await asyncio.sleep(0.03)

    async def state(self):
        return await self.eval_js(
            "({done: WOB_DONE_GLOBAL, reward: WOB_RAW_REWARD_GLOBAL, reward_reason: WOB_REWARD_REASON, episode: WOB_EPISODE_ID})"
        )

    async def screenshot(self):
        return base64.b64decode((await self.send("Page.captureScreenshot", format="png"))["data"])

    async def click(self, x, y, end=None):
        await self.send("Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y)
        await self.send(
            "Input.dispatchMouseEvent", type="mousePressed", x=x, y=y, button="left", clickCount=1
        )
        try:
            if end:
                x, y = end
                await self.send(
                    "Input.dispatchMouseEvent", type="mouseMoved", x=x, y=y, button="left", buttons=1
                )
        finally:
            await self.send(
                "Input.dispatchMouseEvent", type="mouseReleased", x=x, y=y, button="left", clickCount=1
            )

    async def hotkey(self, keys):
        if not isinstance(keys, list) or not keys or not all(isinstance(k, str) and k for k in keys):
            raise ValueError("Expected a nonempty array of keys")
        aliases = {
            "ctrl": "Control",
            "cmd": "Meta",
            "alt": "Alt",
            "shift": "Shift",
            "enter": "Enter",
            "tab": "Tab",
            "escape": "Escape",
            "backspace": "Backspace",
            "space": " ",
        }
        flags = {"Alt": 1, "Control": 2, "Meta": 4, "Shift": 8}
        codes = {
            "Enter": 13,
            "Tab": 9,
            "Escape": 27,
            "Backspace": 8,
            "ArrowLeft": 37,
            "ArrowRight": 39,
            "ArrowUp": 38,
            "ArrowDown": 40,
        }
        held = []
        mods = 0
        try:
            for key in keys:
                key = aliases.get(key.lower(), key)
                mods |= flags.get(key, 0)
                vk = codes.get(key, ord(key.upper()) if len(key.upper()) == 1 else 0)
                text = key if len(key) == 1 else "\r" if key == "Enter" else ""
                await self.send(
                    "Input.dispatchKeyEvent",
                    type="keyDown",
                    key=key,
                    modifiers=mods,
                    windowsVirtualKeyCode=vk,
                    text="" if mods & 7 else text,
                )
                held.append((key, vk))
        finally:
            for key, vk in reversed(held):
                mods &= ~flags.get(key, 0)
                await self.send(
                    "Input.dispatchKeyEvent", type="keyUp", key=key, modifiers=mods, windowsVirtualKeyCode=vk
                )
