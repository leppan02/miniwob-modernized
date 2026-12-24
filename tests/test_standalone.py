import json
import re
import unittest
from unittest.mock import AsyncMock, patch

from miniwob_modernized import load_environment
from miniwob_modernized.browser import PAGES
from miniwob_modernized.env import calls, point

CLICK = (
    "<tool_call><function=computer_use><parameter=action>left_click</parameter>"
    "<parameter=coordinate>[500,500]</parameter></function></tool_call>"
)


class StandaloneTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.env = load_environment(max_turns=1)
        self.client = AsyncMock()
        self.client.chat.return_value = CLICK
        mock_driver = patch("miniwob_modernized.env.Browser")
        self.driver = mock_driver.start()
        self.addCleanup(mock_driver.stop)
        self.browser = self.driver.return_value.__aenter__.return_value
        self.browser.open.return_value = "Click the button"
        self.browser.screenshot.return_value = b"image"
        self.browser.state.side_effect = [{"done": False}, {"done": True, "reward": 1, "reward_reason": None}]

    def test_pages_exist(self):
        index = (PAGES / "index.html").read_text()
        self.assertEqual(len(self.env.tasks), 79)
        for task in self.env.tasks:
            self.assertTrue((PAGES / "miniwob" / task).is_file(), task)
            self.assertIn(json.dumps(task), index)

    def test_assets_are_local(self):
        for page in PAGES.rglob("*.html"):
            for ref in re.findall(
                r'<(?:script|link|img)\b[^>]*?\b(?:src|href)=["\x27]([^"\x27]+)',
                page.read_text(),
                re.IGNORECASE,
            ):
                asset = (page.parent / ref).resolve()
                self.assertTrue(asset.is_relative_to(PAGES) and asset.is_file(), (page, ref))

    async def test_seed_and_last_turn_reward(self):
        result = await self.env.run("click-button.html", client=self.client, model="test", seed=42)
        self.browser.open.assert_awaited_once_with("click-button.html", 42)
        self.assertEqual(result["end_reason"], "task_done")
        self.assertEqual(result["reward"], 1)
        self.assertIsNone(result["reward_reason"])
        self.driver.return_value.__aexit__.assert_awaited_once()

    async def test_cleanup_on_error(self):
        self.client.chat.side_effect = RuntimeError("model offline")
        with self.assertRaisesRegex(RuntimeError, "model offline"):
            await self.env.run("click-button.html", client=self.client, model="test")
        self.driver.return_value.__aexit__.assert_awaited_once()

    async def test_unknown_task(self):
        with self.assertRaises(ValueError):
            await self.env.run("../missing.html", client=self.client, model="test")
        self.driver.assert_not_called()

    async def test_stops_action_batch_after_completion(self):
        self.client.chat.return_value = CLICK * 2
        await self.env.run("click-button.html", client=self.client, model="test")
        self.browser.click.assert_awaited_once_with(200, 200, end=None)

    def test_rejects_invalid_coordinates(self):
        for coords in ("[true,1]", "[NaN,0]", "[0,Infinity]", "[1]", "null", "[1,-5]"):
            with self.subTest(coords=coords), self.assertRaises(ValueError):
                point(coords)

    def test_ignores_hidden_actions(self):
        self.assertEqual(len(list(calls("<think>" + CLICK + "</think>" + CLICK))), 1)

    async def test_vision(self):
        self.client.chat.side_effect = [
            "<tool_call><function=view_image><parameter=filename>screenshot_0.png</parameter><parameter=question>Where?</parameter></function></tool_call>",
            "center",
            CLICK,
        ]
        self.browser.state.side_effect = [{"done": False}, {"done": False}, {"done": True, "reward": 1}]
        result = await load_environment(3).run("click-button.html", client=self.client, model="test")
        self.assertEqual(result["timeline"][1], {"type": "vision", "content": "center"})
        self.assertEqual(result["reward"], 1)
