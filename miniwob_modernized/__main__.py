"""Manual task viewer or model-driven episode."""

import argparse
import asyncio
import os
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

from . import ChatClient, load_environment
from .browser import PAGES


class LocalFiles(SimpleHTTPRequestHandler):
    def end_headers(self):
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; script-src 'self' 'unsafe-inline' 'unsafe-eval'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'none'; frame-ancestors 'self'",
        )
        super().end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--task", default="click-button.html")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--model", help="Run an episode instead of serving the debugger")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000/v1")
    parser.add_argument("--max-turns", type=int, default=100)
    args = parser.parse_args()
    env = load_environment(args.max_turns)
    if args.task not in env.tasks:
        parser.error("Unknown task filename")
    if args.model:
        client = ChatClient(args.base_url, os.getenv("MINIWOB_API_KEY", "EMPTY"))
        result = asyncio.run(env.run(args.task, seed=args.seed, model=args.model, client=client))
        print(result["end_reason"], result["reward"])
        return
    with ThreadingHTTPServer(("127.0.0.1", args.port), partial(LocalFiles, directory=str(PAGES))) as http:
        print(f"Open http://127.0.0.1:{http.server_port}/?task={args.task}&seed={args.seed}", flush=True)
        try:
            http.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
