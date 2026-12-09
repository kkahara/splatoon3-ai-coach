"""Bounded request-body reads for untrusted public routes.

Large media never passes through these helpers: ordinary uploads go direct to
object storage. Stripe and JSON control-plane routes must keep a hard ceiling
even when ``Content-Length`` is missing (chunked) or spoofed low.
"""

from __future__ import annotations

from fastapi import HTTPException, Request

# Stripe Checkout webhooks are small JSON events; keep headroom without
# allowing multi-megabyte memory pressure on the shared web process.
DEFAULT_WEBHOOK_BODY_BYTES = 256 * 1024
# Control-plane JSON (auth, contact, feedback, admin actions).
DEFAULT_JSON_BODY_BYTES = 64 * 1024


class BodyTooLarge(Exception):
    """The request body exceeded the route budget before parsing."""

    def __init__(self, limit: int) -> None:
        self.limit = limit
        super().__init__(f"body exceeds {limit} bytes")


async def read_limited_body(request: Request, max_bytes: int) -> bytes:
    """Read at most ``max_bytes`` from the request body.

    Rejects an advertised ``Content-Length`` above the budget before reading.
    For chunked or missing lengths, stops once the cumulative stream exceeds
    the budget so a client cannot force unbounded buffering.
    """
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive")
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            length = int(declared)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail="invalid content-length") from exc
        if length < 0:
            raise HTTPException(status_code=400, detail="invalid content-length")
        if length > max_bytes:
            raise BodyTooLarge(max_bytes)
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        if not chunk:
            continue
        total += len(chunk)
        if total > max_bytes:
            raise BodyTooLarge(max_bytes)
        chunks.append(chunk)
    return b"".join(chunks)
