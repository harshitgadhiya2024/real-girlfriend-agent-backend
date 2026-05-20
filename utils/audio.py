import base64
from typing import Iterable, List


def bytes_to_b64(data: bytes) -> str:
    return base64.b64encode(data).decode("utf-8")


def b64_to_bytes(data: str) -> bytes:
    return base64.b64decode(data)


def chunk_bytes(data: bytes, chunk_size: int = 4096) -> List[bytes]:
    return [data[i : i + chunk_size] for i in range(0, len(data), chunk_size)]


def concat_chunks(chunks: Iterable[bytes]) -> bytes:
    return b"".join(chunks)
