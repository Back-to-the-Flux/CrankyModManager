"""Game-relative path handling. Everything is stored as lower-case-insensitive keys with '/'."""


def norm(p: str) -> str:
    """Normalise a game-relative path: forward slashes, no leading './' or '/'."""
    p = p.replace("\\", "/").strip()
    while p.startswith("./"):
        p = p[2:]
    return p.lstrip("/")


def key(p: str) -> str:
    """Comparison key (Windows paths are case-insensitive)."""
    return norm(p).lower()
