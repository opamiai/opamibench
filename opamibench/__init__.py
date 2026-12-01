"""OpamiBench: how much private data does a redaction tool miss?"""


class Unsupported(Exception):
    """Raise from a system for a document it cannot process (language, size). It is skipped, not scored as empty."""
