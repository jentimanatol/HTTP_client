"""Reproduce the socket assignment tests. Playwright is optional for the browser test."""

import argparse
from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import tempfile
import time
from urllib.request import getproxies

PROJECT = Path(__file__).resolve().parent
LOCAL = "127.0.0.1"
PUBLIC_HOST = "gaia.cs.umass.edu"
PUBLIC_PATH = "/wireshark-labs/HTTP-wireshark-file1.html"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


@contextmanager
def server(root, concurrent=False):
    # Let the OS choose an available test port, independently of the demo port.
    with socket.socket() as reserve:
        reserve.bind((LOCAL, 0))
        port = reserve.getsockname()[1]
    command = [sys.executable, str(PROJECT / "myserver.py"), str(port), "--root", str(root)]
    if concurrent:
        command.append("--concurrent")

    flags = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    with tempfile.TemporaryFile(mode="w+b") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        try:
            deadline = time.monotonic() + 5
            while True:
                try:
                    with socket.create_connection((LOCAL, port), timeout=0.2):
                        break
                except OSError:
                    if process.poll() is not None or time.monotonic() > deadline:
                        raise RuntimeError("server did not start")
                    time.sleep(0.05)
            print(f"START {'threaded' if concurrent else 'sequential'} server on {LOCAL}:{port}")
            yield port
        finally:
            if process.poll() is None:
                stop = signal.CTRL_BREAK_EVENT if os.name == "nt" else signal.SIGTERM
                process.send_signal(stop)
            try:
                exit_code = process.wait(timeout=8)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
                raise
            finally:
                log.seek(0)
                for line in log.read().decode(errors="replace").splitlines():
                    if not line.startswith("Listening on"):
                        print(f"  server | {line}")
            require(exit_code == 0, f"server exit status {exit_code}")
            print(f"PASS graceful shutdown: exit={exit_code}")


def client(host, port, method, path, proxy=None):
    command = [sys.executable, str(PROJECT / "myclient.py"), host, str(port), method, str(path)]
    if proxy:
        command.extend(("--http-proxy", proxy))
    result = subprocess.run(command, capture_output=True, timeout=20)
    if result.returncode:
        raise RuntimeError(result.stderr.decode(errors="replace").strip())
    head, separator, body = result.stdout.partition(b"\r\n\r\n")
    require(separator, "response is missing the blank-line separator")
    return head.split(b"\r\n", 1)[0].decode("ascii"), body


def send_raw(port, request):
    with socket.create_connection((LOCAL, port), timeout=3) as connection:
        connection.sendall(request)
        connection.shutdown(socket.SHUT_WR)
        with connection.makefile("rb") as reader:
            return reader.read()


def browser_test(port, executable):
    # This optional dependency is used for the test, never by the server or client.
    from playwright.sync_api import sync_playwright

    with sync_playwright() as runtime:
        with runtime.chromium.launch(executable_path=executable, headless=True, args=["--no-sandbox"]) as browser:
            page = browser.new_page()
            response = page.goto(f"http://{LOCAL}:{port}/index.html", timeout=10000)
            heading = page.locator("h1").inner_text()
            require(response is not None and response.status == 200, "browser GET failed")
            require(heading == "Socket server works", "browser page heading differs")
            print(f"PASS Chromium {browser.version}: status={response.status}, heading={heading!r}")


def main():
    parser = argparse.ArgumentParser(description="Run the socket assignment test cases.")
    parser.add_argument("--browser", action="store_true", help="use installed Playwright Chromium")
    parser.add_argument("--browser-executable", help="explicit Chromium executable for the browser test")
    parser.add_argument("--internet", action="store_true", help="test the public lab URL")
    parser.add_argument("--use-env-proxy", action="store_true", help="use the configured HTTP proxy for the public test")
    args = parser.parse_args()
    print(f"Python {sys.version.split()[0]} on {sys.platform}")

    with tempfile.TemporaryDirectory() as directory:
        workspace = Path(directory)
        root = workspace / "www"
        root.mkdir()
        index = root / "index.html"
        shutil.copyfile(PROJECT / "www" / "index.html", index)
        fixture = PROJECT / "samples" / "upload.txt"

        with server(root) as port:
            status, body = client(LOCAL, port, "GET", "index.html")
            require(status == "HTTP/1.0 200 OK" and body == index.read_bytes(), "local GET differs")
            print(f"PASS local client GET /index.html: {status}, {len(body)} body bytes, matches fixture")

            if args.browser or args.browser_executable:
                browser_test(port, args.browser_executable)

            status, _ = client(LOCAL, port, "GET", "missing.html")
            require(status == "HTTP/1.0 404 Not Found", "wrong missing-file status")
            print(f"PASS missing-file GET: {status}")

            status, reply = client(LOCAL, port, "PUT", fixture)
            stored = (root / fixture.name).read_bytes()
            require(status == "HTTP/1.0 200 OK" and stored == fixture.read_bytes(), "text upload differs")
            print(f"PASS client PUT /upload.txt: {status}, {len(stored)} saved bytes, reply={reply.decode().strip()!r}")
            print(f"  verified SHA-256: {sha256(stored).hexdigest()}")

            source = workspace / "binary sample.bin"
            source.write_bytes(bytes(range(256)) * 1024)
            status, _ = client(LOCAL, port, "PUT", source)
            require(status == "HTTP/1.0 200 OK" and (root / source.name).read_bytes() == source.read_bytes(), "binary upload differs")
            status, body = client(LOCAL, port, "GET", source.name)
            require(status == "HTTP/1.0 200 OK" and body == source.read_bytes(), "binary download differs")
            print(f"PASS binary PUT and GET with a space in the name: {len(body)} bytes round-trip")

            empty = workspace / "empty.bin"
            empty.touch()
            status, _ = client(LOCAL, port, "PUT", empty)
            require(status == "HTTP/1.0 200 OK" and (root / empty.name).stat().st_size == 0, "empty upload differs")
            print("PASS empty PUT: HTTP/1.0 200 OK, 0 bytes saved")

            reply = send_raw(port, b"PUT /upload.txt HTTP/1.0\r\nContent-Length: 9\r\n\r\npartial")
            require(reply.startswith(b"HTTP/1.0 400 Bad Request\r\n"), "incomplete upload did not fail")
            require((root / fixture.name).read_bytes() == stored and not list(root.glob(".upload-*")), "incomplete upload left changes")
            print("PASS incomplete length-framed PUT: 400, existing file preserved, temporary file removed")

        with server(root, concurrent=True) as port:
            with socket.create_connection((LOCAL, port), timeout=3) as blocked:
                blocked.sendall(b"GET /index.html HTTP/1.0\r\n")
                started = time.monotonic()
                status, body = client(LOCAL, port, "GET", "index.html")
                elapsed = time.monotonic() - started
                require(status == "HTTP/1.0 200 OK" and body == index.read_bytes() and elapsed < 3, "threaded server blocked another client")
                print(f"PASS concurrent GET: second client returned {status} in {elapsed:.3f} s while first request was incomplete")
                blocked.sendall(b"\r\n")
                with blocked.makefile("rb") as reader:
                    require(reader.read().endswith(index.read_bytes()), "first concurrent response differs")

    if args.internet:
        proxy = getproxies().get("http") if args.use_env_proxy else None
        if args.use_env_proxy and not proxy:
            raise RuntimeError("no environment HTTP proxy is configured")
        status, body = client(PUBLIC_HOST, 80, "GET", PUBLIC_PATH, proxy)
        require(" 200 " in status and b"Congratulations" in body, "unexpected response from the public lab server")
        route = "configured HTTP proxy" if proxy else "direct TCP connection"
        print(f"PASS Internet GET {PUBLIC_HOST}{PUBLIC_PATH} via {route}: {status}, {len(body)} body bytes")
        print(f"  body excerpt: {body[:110].decode('ascii', errors='replace').strip()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
