"""Errors whose message is written for the person or agent who will read it."""


class GlitchLensError(Exception):
    """A problem the caller can understand and act on."""

    def __init__(self, message: str) -> None:
        # names of files and decoder messages come from outside: one line, printable, bounded
        text = "".join(ch if ch.isprintable() else " " for ch in message)
        super().__init__(text if len(text) <= 500 else text[:499] + "…")


def reason(e: BaseException) -> str:
    """The short text of a system or decoder error, without the full path that Python adds."""
    return str(getattr(e, "strerror", None) or type(e).__name__)


class OutOfMemory(GlitchLensError):
    """The computer ran out of memory; the same call can work later."""
