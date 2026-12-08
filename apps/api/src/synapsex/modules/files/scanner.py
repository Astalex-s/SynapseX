from socket import create_connection
from struct import pack
from time import monotonic
from typing import Literal

ScanVerdict = Literal["clean", "rejected"]


class ScanUnavailable(Exception):
    pass


class ClamScanner:
    def __init__(self, host: str, port: int = 3310, timeout: float = 30) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout

    def __call__(self, data: bytes) -> ScanVerdict:
        deadline = monotonic() + self.timeout

        def remaining() -> float:
            budget = deadline - monotonic()
            if budget <= 0:
                raise ScanUnavailable
            return budget

        try:
            with create_connection((self.host, self.port), timeout=remaining()) as conn:
                conn.sendall(b"zINSTREAM\0")
                # INSTREAM receives length-prefixed chunks and a zero-length terminator.
                for offset in range(0, len(data), 64 * 1024):
                    chunk = data[offset : offset + 64 * 1024]
                    conn.settimeout(remaining())
                    conn.sendall(pack("!I", len(chunk)) + chunk)
                conn.settimeout(remaining())
                conn.sendall(pack("!I", 0))
                reply = bytearray()
                while len(reply) < 4096 and b"\0" not in reply:
                    conn.settimeout(remaining())
                    packet = conn.recv(512)
                    if not packet:
                        break
                    reply.extend(packet)
        except OSError as error:
            raise ScanUnavailable from error
        if reply == b"stream: OK\0":
            return "clean"
        if reply.startswith(b"stream: ") and reply.endswith(b" FOUND\0") and reply.count(0) == 1:
            return "rejected"
        raise ScanUnavailable
