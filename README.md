# MiniWoB Modernized

Run 79 seeded browser tasks from a local checkout. The viewer, Python runner
and tests use the Python 3.9+ standard library. JavaScript and CSS are bundled.
No package installation, container images, or CDN access are required.

## Try a task

From the repository root, run the local viewer.

```sh
python3 -m miniwob_modernized
```

Open [the viewer](http://127.0.0.1:8765), choose a task and seed, and click
**Start or reset**. The score updates when the task ends. The viewer binds
only to localhost. Use `--port` to select another port.

![Sixteen MiniWoB tasks running in a four-by-four grid](docs/tasks.gif)

The animation shows an earlier layout. Current tasks use locally served controls.

## Check local Chrome

The automated runner uses an installed Chrome or Chromium on macOS or Linux
through a private DevTools pipe. Each episode uses a temporary browser profile.
Set `CHROME_BIN` to select a browser executable and `CHROME_VERBOSE=1` to see logs.
The task browser blocks HTTP, HTTPS and WebSocket requests.

```sh
python3 -S -m unittest discover -s tests
python3 -S -m unittest -v tests.local_chrome
```

The first command runs unit tests. The second opens every retained task page,
checks local resources, and tests pointer clicks, text entry, scoring and screenshots.

## Optional model runs

Supply your own OpenAI-compatible endpoint supporting image inputs and XML
tool calls in message content. The runner sends prompts and requested screenshots
to that endpoint. Use a local endpoint to keep inference offline. Set
`MINIWOB_API_KEY` if your server requires authentication.

```sh
python3 -m miniwob_modernized --task click-button.html --seed 42 --model your-model --base-url http://127.0.0.1:8000/v1
```

```python
import asyncio
from miniwob_modernized import ChatClient, load_environment

env = load_environment(max_turns=100)
client = ChatClient("http://127.0.0.1:8000/v1")
result = asyncio.run(env.run("click-button.html", seed=42, client=client, model="your-model"))
print(result["end_reason"], result["reward"])
```

`env.tasks` lists enabled filenames. The result contains raw task reward,
completion status, messages, PNG frames and the planner and vision timeline.
The local runner replaces the previous remote gateway, benchmark and CLI tools.
Task layouts and scoring can differ from older snapshots.

## Licensing

See [third-party notices](THIRD_PARTY_NOTICES.md) for component licenses.
