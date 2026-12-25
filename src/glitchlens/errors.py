"""Errors whose message is written for the person or agent who will read it."""


class GlitchLensError(Exception):
    """A problem the caller can understand and act on."""


class OutOfMemory(GlitchLensError):
    """The computer ran out of memory; the same call can work later."""
