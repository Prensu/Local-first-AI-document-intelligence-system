"""Start the actual CLI on loopback with an isolated data directory."""
from contextlib import contextmanager
from pathlib import Path
import socket
import subprocess
import sys
import time

BASE = Path(__file__).resolve().parents[1]
SAMPLE = BASE / "examples" / "cooperative-scan.pdf"


@contextmanager
def local_server(root):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    server = subprocess.Popen(
        [sys.executable, "-m", "backend", "--data", str(root), "serve", "--port", str(port)],
        cwd=BASE)
    try:
        for _ in range(100):
            if server.poll() is not None:
                raise RuntimeError("Server failed to start")
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=.25):
                    break
            except OSError:
                time.sleep(.1)
        else:
            raise RuntimeError("Server failed to start")
        yield f"127.0.0.1:{port}"
    finally:
        if server.poll() is None:
            server.terminate()
            try:
                server.wait(timeout=30)
            except subprocess.TimeoutExpired:
                server.kill()
                server.wait()
