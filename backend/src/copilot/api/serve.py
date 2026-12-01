"""Start the API on Railway's port and also on 8000.

The hosted domain has been aimed at 8080 while local Compose uses 8000.
Listening on both means either target reaches the same process.
"""

from __future__ import annotations

import os
import socket
import threading

import uvicorn

_EXTRA_PORTS = (8000, 8080)


def main() -> None:
    port = int(os.environ.get("PORT", "8080"))
    for extra in _EXTRA_PORTS:
        if extra == port:
            continue
        threading.Thread(target=_accept, args=(extra, port), name=f"port-{extra}", daemon=True).start()
    uvicorn.run("copilot.api.app:app", host="0.0.0.0", port=port)


def _accept(listen_port: int, target_port: int) -> None:
    server = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        server.bind(("0.0.0.0", listen_port))
    except OSError:
        server.close()
        return
    server.listen(64)
    while True:
        client, _address = server.accept()
        threading.Thread(target=_bridge, args=(client, target_port), daemon=True).start()


def _bridge(client: socket.socket, target_port: int) -> None:
    try:
        upstream = socket.create_connection(("127.0.0.1", target_port), timeout=10)
    except OSError:
        client.close()
        return

    def pump(source: socket.socket, destination: socket.socket) -> None:
        try:
            while True:
                chunk = source.recv(65536)
                if not chunk:
                    break
                destination.sendall(chunk)
        except OSError:
            pass
        finally:
            for sock in (source, destination):
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    left = threading.Thread(target=pump, args=(client, upstream), daemon=True)
    right = threading.Thread(target=pump, args=(upstream, client), daemon=True)
    left.start()
    right.start()


if __name__ == "__main__":
    main()
