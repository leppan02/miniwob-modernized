"""Opt-in offline Chrome checks with no external browser automation packages."""

import json
import struct
import unittest

from miniwob_modernized import load_environment
from miniwob_modernized.browser import PAGES, Browser


class LocalChromeTest(unittest.IsolatedAsyncioTestCase):
    async def test_all_pages_offline(self):
        async with Browser() as browser:
            for path in sorted((PAGES / "miniwob").glob("*.html")):
                with self.subTest(task=path.name):
                    question = await browser.open(path.name, 42)
                    if path.name in load_environment().tasks:
                        self.assertTrue(question)
                    for event in browser.events:
                        self.assertEqual(event["method"], "Network.requestWillBeSent", str(event)[:300])
                        self.assertTrue(
                            event["params"]["request"]["url"].startswith(("file:", "data:", "blob:"))
                        )

    async def test_click_button(self):
        async with Browser() as browser:
            task = await browser.open("click-button.html", 42)
            self.assertEqual(task, await browser.open("click-button.html", 42))
            self.assertRegex(task, r'^Click on the "[^"]+" button\.$')
            frame = await browser.screenshot()
            self.assertEqual(frame[:8], b"\x89PNG\r\n\x1a\n")
            self.assertEqual(struct.unpack(">II", frame[16:24]), (400, 400))
            label = json.dumps(task.split('"')[1])
            await self.click_element(
                browser, f"[...document.querySelectorAll('#area button')].find(b=>b.innerText==={label})"
            )
            state = await browser.state()
            self.assertTrue(state["done"])
            self.assertEqual(state["episode"], 1)
            self.assertEqual(state["reward"], 1)
            self.assertIsNone(state["reward_reason"])

    async def click_element(self, browser, expression):
        point = await browser.eval_js(f"""(() => {{
            const el = {expression};
            el.scrollIntoView({{block:'center'}});
            const r=el.getBoundingClientRect();
            return [r.x+r.width/2,r.y+r.height/2];
        }})()""")
        await browser.click(*point)

    async def test_menu_and_typing(self):
        async with Browser() as browser:
            task = await browser.open("click-pie-nodelay.html", 42)
            label = json.dumps(task.split('"')[1])
            await self.click_element(browser, "document.querySelector('#open')")
            await self.click_element(
                browser, f"[...document.querySelectorAll('button')].find(b=>b.innerText==={label})"
            )
            self.assertEqual((await browser.state())["reward"], 1)
            task = await browser.open("enter-text.html", 42)
            await self.click_element(browser, "document.querySelector('#tt')")
            await browser.send("Input.insertText", text=task.split('"')[1])
            await self.click_element(browser, "document.querySelector('#subbtn')")
            self.assertEqual((await browser.state())["reward"], 1)
