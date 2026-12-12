"""python -m clipforge entry point."""

from __future__ import annotations

import argparse
import sys

import uvicorn

from clipforge.config import load_config
from clipforge.logging_setup import setup_logging


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="CLIPFORGE AI sidecar")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--data-dir", default=None)
    parser.add_argument("--token", default=None, help="Prefer CLIPFORGE_TOKEN env")
    parser.add_argument("--log-level", default="INFO")
    args = parser.parse_args(argv)

    config = load_config(
        port=args.port,
        data_dir=args.data_dir,
        token=args.token,
        host=args.host,
        log_level=args.log_level,
    )
    setup_logging(config.logs_dir, config.log_level)

    # Import after logging is configured
    from clipforge.app import create_app

    app = create_app(config)
    uvicorn.run(
        app,
        host=config.host,
        port=config.port,
        log_level=config.log_level.lower(),
        access_log=False,
    )


if __name__ == "__main__":
    main()
