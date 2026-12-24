"""Local task runner. Only an explicitly supplied model endpoint receives requests."""

import asyncio
import base64
import json
import re
from dataclasses import dataclass
from urllib.request import Request, urlopen

from .browser import Browser
from .miniwob_tasks import MINIWOB_TASKS

PROMPT = """Complete the browser task. Use a coordinate range of 0 to 1000 on both axes.
Reply with XML. Example: <tool_call><function=computer_use><parameter=action>left_click</parameter><parameter=coordinate>[500,500]</parameter></function></tool_call>
Other actions: type (text), left_click_drag (coordinate and coordinate2), scroll or hscroll
(coordinate and pixels), hotkey (keys as JSON array), screenshot (no arguments).
Up to five actions per message. To inspect a captured screenshot, ask a vision assistant:
<tool_call><function=view_image><parameter=filename>screenshot_0.png</parameter><parameter=question>Where is the target?</parameter></function></tool_call>
Place the vision request last."""


@dataclass
class ChatClient:
    base_url: str
    api_key: str = "EMPTY"
    timeout: float = 120

    async def chat(self, *, model, messages):
        request = Request(
            self.base_url.rstrip("/") + "/chat/completions",
            data=json.dumps({"model": model, "messages": messages}).encode(),
            headers={"Content-Type": "application/json", "Authorization": "Bearer " + self.api_key},
        )

        def complete():
            with urlopen(request, timeout=self.timeout) as response:
                return json.load(response)["choices"][0]["message"]["content"]

        return await asyncio.to_thread(complete)


def calls(text):
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).split("<think>")[0]
    blocks = re.findall(r"<tool_call>\s*<function=(\w+)>(.*?)</function>\s*</tool_call>", text, re.DOTALL)
    if not blocks or len(blocks) > 5:
        raise ValueError("Expected one to five tool calls")
    for i, (name, body) in enumerate(blocks):
        args = dict(re.findall(r"<parameter=(\w+)>(.*?)</parameter>", body, re.DOTALL))
        if name == "view_image" and i == len(blocks) - 1:
            yield name, args
        elif name == "computer_use":
            yield args.pop("action").strip(), args
        else:
            raise ValueError("Expected computer_use or one final view_image")


def point(value):
    coords = json.loads(value)
    if (
        not isinstance(coords, list)
        or len(coords) != 2
        or not all(type(x) in (int, float) and 0 <= x <= 1000 for x in coords)
    ):
        raise ValueError("Expected two coordinates in [0, 1000]")
    return tuple(min(399, int(n * 0.4)) for n in coords)


async def act(browser, action, args):
    if action == "type":
        await browser.send("Input.insertText", text=args["text"])
    elif action == "hotkey":
        await browser.hotkey(json.loads(args["keys"]))
    elif action in ("left_click", "left_click_drag"):
        end = point(args["coordinate2"]) if action == "left_click_drag" else None
        await browser.click(*point(args["coordinate"]), end=end)
    elif action in ("scroll", "hscroll"):
        x, y = point(args["coordinate"])
        pixels = int(args["pixels"])
        await browser.send(
            "Input.dispatchMouseEvent",
            type="mouseWheel",
            x=x,
            y=y,
            deltaX=pixels if action == "hscroll" else 0,
            deltaY=pixels if action == "scroll" else 0,
        )
    else:
        raise ValueError("Unknown action")


async def inspect_frame(client, model, frames, args):
    match = re.fullmatch(r"screenshot_(\d+)(?:\.(?:png|jpe?g))?", args["filename"].strip())
    if not match or int(match[1]) >= len(frames):
        raise ValueError("Unknown screenshot")
    image = base64.b64encode(frames[int(match[1])]).decode()
    question = args.get("context", "") + "\n" + args["question"]
    answer = await client.chat(
        model=model,
        messages=[
            {"role": "system", "content": "Answer from the screenshot. Give positions on a 0 to 1000 grid."},
            {
                "role": "user",
                "content": [
                    {"type": "image_url", "image_url": {"url": "data:image/png;base64," + image}},
                    {"type": "text", "text": question},
                ],
            },
        ],
    )
    return answer.split("</think>")[-1].strip()


@dataclass
class MiniWoBEnv:
    max_turns: int = 100
    tasks = MINIWOB_TASKS

    async def run(self, task, *, client, model, seed=0):
        if task not in self.tasks or self.max_turns < 1:
            raise ValueError("Expected a known task and positive turn budget")
        async with Browser() as browser:
            instruction = await browser.open(task, seed)
            messages = [
                {"role": "system", "content": PROMPT},
                {"role": "user", "content": instruction + " Initial image: screenshot_0.png"},
            ]
            frames = [await browser.screenshot()]
            timeline = []
            turns = failures = 0
            state = await browser.state()
            while not state["done"] and turns < self.max_turns and failures < 2:
                text = await client.chat(model=model, messages=messages)
                turns += 1
                messages.append({"role": "assistant", "content": text})
                timeline.append({"type": "planner", "content": text})
                feedback = []
                try:
                    for action, args in calls(text):
                        if action == "view_image":
                            if turns == self.max_turns:
                                break
                            turns += 1
                            answer = await inspect_frame(client, model, frames, args)
                            timeline.append({"type": "vision", "content": answer})
                            feedback.append(answer)
                        elif action == "screenshot":
                            frames.append(await browser.screenshot())
                            feedback.append(f"Captured screenshot_{len(frames) - 1}.png")
                        else:
                            await act(browser, action, args)
                            await asyncio.sleep(0.15)
                            feedback.append(f"Executed {action}")
                        state = await browser.state()
                        if state["done"]:
                            break
                    failures = 0
                except (KeyError, ValueError) as exc:
                    failures += 1
                    feedback.append(f"Invalid tool arguments: {exc}")
                messages.append({"role": "user", "content": "\n".join(feedback)})
            reason = "task_done" if state["done"] else "parse_failed" if failures == 2 else "max_turns"
            return dict(
                state,
                task=task,
                seed=seed,
                instruction=instruction,
                end_reason=reason,
                screenshots=frames,
                messages=messages,
                timeline=timeline,
            )


def load_environment(max_turns=100):
    return MiniWoBEnv(max_turns)
