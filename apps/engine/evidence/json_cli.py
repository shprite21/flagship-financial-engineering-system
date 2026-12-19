"""Transport framing for a single canonical JSON CLI record."""


def remove_record_terminator(raw: bytes) -> bytes:
    """Accept one LF or CRLF; leave all other bytes for canonical verification."""
    return raw.removesuffix(b"\r\n") if raw.endswith(b"\r\n") else raw.removesuffix(b"\n")
