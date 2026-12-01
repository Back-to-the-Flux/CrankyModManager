"""Cranky ModManager: a mod manager for Dragon's Dogma 2."""
import os

__version__ = "1.1.3"

# Norton's network monitoring sets SSLKEYLOGFILE (to a pipe, \\.\nllMonFltProxy\...) in programs
# it watches. The OpenSSL in the exe's Python then aborts the whole program on the first https
# request ("no OPENSSL_Applink"). The manager never needs TLS key logging, so drop it.
os.environ.pop("SSLKEYLOGFILE", None)
