#!/usr/bin/env python3
"""Check that this Python can negotiate post-quantum TLS key exchange.

OpenSSL 3.5 and later offer the hybrid X25519MLKEM768 group by default in
TLS 1.3, so a Python linked against OpenSSL >= 3.5 gets post-quantum key
exchange with no code changes. This script uses only the standard library
`ssl` module; it implements no cryptography of its own.

Usage:
    python3 scripts/check_pqc_tls.py            # version check only, no network
    python3 scripts/check_pqc_tls.py --probe    # also TLS 1.3 handshake probes

Exit codes: 0 = OK, 1 = OpenSSL too old or not OpenSSL, 2 = a probe failed.

The probe opens a TLS connection, completes the handshake, and closes it. It
sends no HTTP request. Python's `ssl` module does not expose the negotiated
key-exchange group, so the probe confirms TLS 1.3 and certificate checks;
the group follows from the OpenSSL version check.
"""

import argparse
import socket
import ssl
import sys

MIN_OPENSSL = (3, 5, 0)
DEFAULT_HOSTS = ("api.multimail.dev", "api.openai.com")


def check_openssl(version_info=None, version_str=None):
    """Return (ok, message) for the linked TLS library."""
    if version_info is None:
        version_info = ssl.OPENSSL_VERSION_INFO
    if version_str is None:
        version_str = ssl.OPENSSL_VERSION
    if not version_str.startswith("OpenSSL"):
        return False, f"{version_str}: not OpenSSL; X25519MLKEM768 default requires OpenSSL >= 3.5.0"
    if tuple(version_info[:3]) < MIN_OPENSSL:
        return False, f"{version_str}: too old; X25519MLKEM768 default requires OpenSSL >= 3.5.0"
    return True, f"{version_str}: OK, X25519MLKEM768 is in the default TLS 1.3 group list"


def make_context():
    """Verified-by-default client context restricted to TLS 1.3."""
    ctx = ssl.create_default_context()
    ctx.minimum_version = ssl.TLSVersion.TLSv1_3
    return ctx


def probe(host, port=443, timeout=10.0):
    """Handshake with host and return the negotiated protocol and cipher."""
    ctx = make_context()
    with socket.create_connection((host, port), timeout=timeout) as sock:
        with ctx.wrap_socket(sock, server_hostname=host) as tls:
            return {"host": host, "version": tls.version(), "cipher": tls.cipher()[0]}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--probe", action="store_true", help="run TLS 1.3 handshake probes")
    parser.add_argument("--host", action="append", help="host to probe (repeatable)")
    args = parser.parse_args(argv)

    ok, message = check_openssl()
    print(message)
    if not ok:
        return 1
    if not args.probe:
        return 0

    status = 0
    for host in args.host or DEFAULT_HOSTS:
        try:
            result = probe(host)
        except (OSError, ssl.SSLError) as exc:
            print(f"{host}: FAIL {exc}")
            status = 2
            continue
        print(f"{host}: {result['version']} {result['cipher']}")
    return status


if __name__ == "__main__":
    sys.exit(main())
