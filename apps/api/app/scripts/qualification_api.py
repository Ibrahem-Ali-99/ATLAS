"""Run a secondary loopback API without startup recovery or background workers."""

import argparse
import os

import uvicorn


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8021)
    options = parser.parse_args()
    if not 1024 <= options.port <= 65535 or options.port == 8020:
        parser.error("choose an unprivileged port distinct from the primary review API (8020)")
    os.environ["ATLAS_QUALIFICATION_API"] = "true"
    uvicorn.run("app.main:app", host="127.0.0.1", port=options.port)


if __name__ == "__main__":
    main()
