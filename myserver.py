"""COMP.5630 Programming Assignment 1. HTTP server by Anatolie Jentimir."""

import argparse
import mimetypes
import os
from pathlib import Path
import shutil
import signal
import socket
import sys
import tempfile
import threading
from urllib.parse import unquote, urlsplit

BUFFER_SIZE = 64 * 1024
HEADER_LIMIT = 32 * 1024
STATUS = {
    200: "OK",
    400: "Bad Request",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    408: "Request Timeout",
    411: "Length Required",
    431: "Request Header Fields Too Large",
    500: "Internal Server Error",
    501: "Not Implemented",
}


class RequestError(Exception):
    """An HTTP error to report to the client."""

    def __init__(self, status):
        self.status = status


def read_request(reader):
    """Read one request without consuming any of its body."""
    line = reader.readline(HEADER_LIMIT + 1)
    if not line:
        return None
    if len(line) > HEADER_LIMIT:
        raise RequestError(431)
    parts = line.split()
    short_put = len(parts) == 2 and parts[0] == b"PUT"
    if not short_put and (len(parts) != 3 or parts[2] not in (b"HTTP/1.0", b"HTTP/1.1")):
        raise RequestError(400)

    remaining = HEADER_LIMIT - len(line)
    headers = {}
    while True:
        header = reader.readline(remaining + 1)
        if len(header) > remaining:
            raise RequestError(431)
        remaining -= len(header)
        if header == b"\r\n":
            break
        name, separator, value = header.partition(b":")
        if not separator or not name or not header.endswith(b"\r\n"):
            raise RequestError(400)
        name = name.lower()
        if name == b"content-length" and name in headers:
            raise RequestError(400)
        headers[name] = value.strip()

    length = headers.get(b"content-length")
    if b"transfer-encoding" in headers:
        raise RequestError(501)
    if length is not None and (not length.isdigit() or len(length) > 18):
        raise RequestError(400)
    if parts[0] == b"PUT" and length is None and not short_put:
        raise RequestError(411)
    return parts[0], parts[1].decode("ascii"), int(length) if length is not None else None


def resolve_file(root, target):
    """Resolve an origin path under the server's document root."""
    url = urlsplit(target)
    if url.scheme or url.netloc or not url.path:
        raise RequestError(400)
    name = unquote(url.path, errors="strict").lstrip("/") or "index.html"
    # Reject Windows path delimiters and keep decoded paths and links inside the root.
    if any(char in name for char in ("\\", ":", "\0")) or ".." in name.split("/"):
        raise RequestError(403)
    file = (root / name).resolve()
    if not file.is_relative_to(root):
        raise RequestError(403)
    return file


def send_headers(connection, status, size, content_type="text/plain; charset=utf-8"):
    allow = "Allow: GET, PUT\r\n" if status == 405 else ""
    message = (
        f"HTTP/1.0 {status} {STATUS[status]}\r\n"
        f"Content-Length: {size}\r\n"
        f"Content-Type: {content_type}\r\n"
        f"{allow}Connection: close\r\n\r\n"
    )
    connection.sendall(message.encode("ascii"))


def send_text(connection, status, text=None):
    body = (text if text is not None else f"{status} {STATUS[status]}\n").encode("utf-8")
    send_headers(connection, status, len(body))
    connection.sendall(body)


def receive_file(reader, target, remaining):
    """Save a complete upload in the destination directory before replacing the file."""
    if not target.parent.is_dir():
        raise RequestError(404)
    if target.exists() and not target.is_file():
        raise RequestError(403)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".upload-", delete=False) as file:
            temporary = Path(file.name)
            if remaining is None:
                # A short PUT ends at EOF after the client half-closes its socket.
                shutil.copyfileobj(reader, file, BUFFER_SIZE)
            else:
                while remaining:
                    chunk = reader.read(min(remaining, BUFFER_SIZE))
                    if not chunk:
                        raise RequestError(400)
                    file.write(chunk)
                    remaining -= len(chunk)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def handle_connection(connection, root):
    with connection, connection.makefile("rb") as reader:
        response_started = False
        try:
            request = read_request(reader)
            if request is None:
                return
            method, target, length = request
            if method not in (b"GET", b"PUT"):
                raise RequestError(405)
            file = resolve_file(root, target)
            if method == b"GET":
                if not file.is_file():
                    raise RequestError(404)
                with file.open("rb") as payload:
                    media_type = mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                    response_started = True
                    send_headers(connection, 200, os.fstat(payload.fileno()).st_size, media_type)
                    while chunk := payload.read(BUFFER_SIZE):
                        connection.sendall(chunk)
            else:
                receive_file(reader, file, length)
                response_started = True
                send_text(connection, 200, f"Saved {file.name}\n")
            print(f'{method.decode("ascii")} {target} -> 200', flush=True)
            return
        except RequestError as exc:
            status = exc.status
        except ValueError:
            status = 400
        except TimeoutError:
            status = 408
        except PermissionError:
            status = 403
        except FileNotFoundError:
            status = 404
        except OSError as exc:
            print(f"Connection or file error: {exc}", file=sys.stderr, flush=True)
            status = 500

        if not response_started:
            try:
                send_text(connection, status)
            except OSError as exc:
                print(f"Could not send HTTP {status}: {exc}", file=sys.stderr, flush=True)
        print(f"Request ended with {status}", flush=True)


def serve(host, port, root, concurrent):
    workers = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as listener:
            if os.name != "nt":
                listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            listener.bind((host, port))
            listener.listen()
            mode = "threaded" if concurrent else "sequential"
            print(f"Listening on {host}:{port} ({mode}), document root {root}", flush=True)
            while True:
                connection, _ = listener.accept()
                connection.settimeout(5)
                if concurrent:
                    workers = [worker for worker in workers if worker.is_alive()]
                    worker = threading.Thread(target=handle_connection, args=(connection, root))
                    try:
                        worker.start()
                    except RuntimeError:
                        connection.close()
                        raise
                    workers.append(worker)
                else:
                    handle_connection(connection, root)
    except KeyboardInterrupt:
        print("Shutdown requested.", flush=True)
    finally:
        for worker in workers:
            worker.join()


def request_shutdown(_signum, _frame):
    """SIGTERM follows the same resource cleanup path as Ctrl+C."""
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description="Serve HTTP files from a document root.")
    parser.add_argument("port", type=int)
    parser.add_argument("--host", default="127.0.0.1", help="IPv4 bind address")
    parser.add_argument("--root", type=Path, default=Path("."), help="document root")
    parser.add_argument("--concurrent", action="store_true", help="start one thread per connection")
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("choose a port between 1024 and 65535")
    root = args.root.resolve()
    if not root.is_dir():
        parser.error("--root must point to an existing directory")

    signal.signal(signal.SIGTERM, request_shutdown)
    if hasattr(signal, "SIGBREAK"):
        signal.signal(signal.SIGBREAK, request_shutdown)
    try:
        serve(args.host, args.port, root, args.concurrent)
    except (OSError, RuntimeError) as exc:
        print(f"myserver: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
