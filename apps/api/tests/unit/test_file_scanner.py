from concurrent.futures import ThreadPoolExecutor
from socket import create_server
from struct import unpack

import pytest

from synapsex.modules.files.scanner import ClamScanner, ScanUnavailable


@pytest.mark.parametrize(
    ("reply", "verdict"),
    [(b"stream: OK\0", "clean"), (b"stream: Synthetic FOUND\0", "rejected"), (b"stream: OK", None)],
)
def test_scanner_requires_complete_verdict(reply: bytes, verdict: str | None) -> None:
    payload = b"synthetic upload"
    with create_server(("127.0.0.1", 0)) as server:
        server.settimeout(3)

        def responder() -> None:
            peer, _ = server.accept()
            with peer, peer.makefile("rb") as stream:
                peer.settimeout(3)
                assert stream.read(10) == b"zINSTREAM\0"
                (size,) = unpack("!I", stream.read(4))
                assert stream.read(size) == payload
                assert stream.read(4) == bytes(4)
                peer.sendall(reply)

        with ThreadPoolExecutor(max_workers=1) as pool:
            job = pool.submit(responder)
            scanner = ClamScanner("127.0.0.1", server.getsockname()[1], timeout=3)
            if verdict is None:
                with pytest.raises(ScanUnavailable):
                    scanner(payload)
            else:
                assert scanner(payload) == verdict
            job.result(timeout=3)
