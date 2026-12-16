"""COMP.5630 Programming Assignment 1. HTTP client by Anatolie Jentimir."""

import argparse
from pathlib import Path
import socket
import sys
from urllib.parse import quote, urlsplit

BUFFER_SIZE = 64 * 1024


def main():
    parser = argparse.ArgumentParser(description="Send an HTTP GET or upload a file with PUT.")
    parser.add_argument("host", help="server name or IP address")
    parser.add_argument("port", type=int)
    parser.add_argument("method", type=str.upper, choices=("GET", "PUT"))
    parser.add_argument("filename", help="remote path for GET or local filename for PUT")
    parser.add_argument("--http-proxy", help="optional http://host:port forward proxy for GET")
    args = parser.parse_args()
    if not 1 <= args.port <= 65535:
        parser.error("port must be between 1 and 65535")
    if any(char.isspace() for char in args.host) or any(char in args.host for char in "/?#@"):
        parser.error("host must be a hostname or IP address")
    if args.http_proxy and args.method != "GET":
        parser.error("--http-proxy supports GET")

    try:
        host = args.host.removeprefix("[").removesuffix("]")
        authority = f"[{host}]" if ":" in host else host
        if args.port != 80:
            authority = f"{authority}:{args.port}"
        endpoint = (host, args.port)

        if args.method == "GET":
            target = "/" + args.filename.lstrip("/")
            target = quote(target, safe="/?&=%:+,;@!$'()*")
            if args.http_proxy:
                proxy = urlsplit(args.http_proxy)
                if proxy.scheme != "http" or not proxy.hostname or proxy.username is not None:
                    parser.error("--http-proxy requires an unauthenticated http://host:port URL")
                endpoint = (proxy.hostname, proxy.port or 80)
                # A forward proxy needs an absolute URL. An origin server expects a path.
                target = f"http://{authority}{target}"
            request = (
                f"GET {target} HTTP/1.0\r\n"
                f"Host: {authority}\r\n"
                "Connection: close\r\n\r\n"
            ).encode("ascii")
            with socket.create_connection(endpoint, timeout=12) as connection:
                connection.sendall(request)
                display_response(connection)
        else:
            source = Path(args.filename)
            # The assignment's two-token PUT sends the basename and delimits the
            # binary body with a TCP write-side shutdown.
            request = f"PUT {quote(source.name)}\r\n\r\n".encode("ascii")
            with source.open("rb") as file, socket.create_connection(endpoint, timeout=12) as connection:
                connection.sendall(request)
                while chunk := file.read(BUFFER_SIZE):
                    connection.sendall(chunk)
                connection.shutdown(socket.SHUT_WR)
                display_response(connection)
    except (OSError, UnicodeError, ValueError) as exc:
        print(f"myclient: {exc}", file=sys.stderr)
        return 1
    return 0


def display_response(connection):
    """Copy the response bytes, including status and headers, until the server closes."""
    while data := connection.recv(BUFFER_SIZE):
        sys.stdout.buffer.write(data)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    raise SystemExit(main())
