"""server.py for the browser tests, on a clock they set: POST /clock {"now": "2026-12-14 16:00"}."""
import pathlib
import sys

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent))
import server


@server.app.post("/clock")
def clock(body: dict):
    server.current_now = lambda: server.clock(body["now"])


if __name__ == "__main__":
    server.main()
