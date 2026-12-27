"""Where the standalone vpp program starts."""
import os
import sys

# The program brings its own libraries. The compilers it starts must use the computer's own.
for name in ("LD_LIBRARY_PATH", "DYLD_LIBRARY_PATH"):
    before = os.environ.pop(name + "_ORIG", None)
    if before is not None:
        os.environ[name] = before
    elif name in os.environ and getattr(sys, "_MEIPASS", None) and sys._MEIPASS in os.environ[name]:
        del os.environ[name]

# Use the computer's own list of trusted certificates for https.
if os.name != "nt" and "SSL_CERT_FILE" not in os.environ:
    for path in ("/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt", "/etc/ssl/ca-bundle.pem", "/etc/ssl/cert.pem"):
        if os.path.exists(path):
            os.environ["SSL_CERT_FILE"] = path
            break

from vpp.cli import main  # noqa: E402

main()
