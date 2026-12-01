"""The server for the smoke run, started by run_smoke.py. Being inside the
tests package, it gets the test isolation first (temporary folders, no copy
to the share, no database server), then starts on empty databases with only
the bootstrap admin. It never sees real data.

    python -m tests.smoke.serve PORT
"""
import sys

import uvicorn

from tests import support


def main() -> None:
    port = int(sys.argv[1])
    support.reset_data(users=False, surveys=False)
    uvicorn.run(support.app_module.app, host="127.0.0.1", port=port, log_level="warning")


if __name__ == "__main__":
    main()
