"""A stand-in for Cloudflare Access, on this machine only: the owner's sign-in and the page the Worker checks it against.

    cd worker && uv run --python 3.13 python ../.claude/skills/verify/access.py <empty or old dir>

Writes a fresh ca.pem and owner.jwt (24 hours) to the directory, then serves the public key until it is stopped."""
import datetime as dt
import http.server
import json
import ssl
import sys
import time
from base64 import urlsafe_b64encode
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization as ser
from cryptography.hazmat.primitives.asymmetric import padding, rsa

PORT = 8811
DOMAIN, AUD, EMAIL = f"localhost:{PORT}", "verify", "owner@example.test"  # DOMAIN and AUD: the Worker's ACCESS_* vars
out = Path(sys.argv[1])
out.mkdir(parents=True, exist_ok=True)


def b64(raw: bytes) -> str:
    return urlsafe_b64encode(raw).decode().rstrip("=")


key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
now = dt.datetime.now(dt.timezone.utc)
name = x509.Name([x509.NameAttribute(x509.NameOID.COMMON_NAME, "localhost")])
cert = (x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key()).serial_number(1)
        .not_valid_before(now - dt.timedelta(hours=1)).not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), False)
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), True).sign(key, hashes.SHA256()))
(out / "ca.pem").write_bytes(cert.public_bytes(ser.Encoding.PEM))
pem = out / "server.pem"
pem.touch(mode=0o600)
pem.write_bytes(key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption()) + (out / "ca.pem").read_bytes())

n = key.public_key().public_numbers().n
certs = json.dumps({"keys": [{"kid": "verify", "kty": "RSA", "alg": "RS256", "use": "sig", "e": "AQAB", "n": b64(n.to_bytes(256))}]}).encode()
claims = {"iss": f"https://{DOMAIN}", "aud": [AUD], "email": EMAIL, "exp": int(time.time()) + 86400}
signed = ".".join(b64(json.dumps(p).encode()) for p in ({"alg": "RS256", "kid": "verify"}, claims))
(out / "owner.jwt").write_text(f"{signed}.{b64(key.sign(signed.encode(), padding.PKCS1v15(), hashes.SHA256()))}")


class Certs(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        found = self.path == "/cdn-cgi/access/certs"
        body = certs if found else b""
        self.send_response(200 if found else 404)
        self.send_header("Content-Length", str(len(body)))  # without it the Worker's fetch fails and every call is a 401
        self.end_headers()
        self.wfile.write(body)


server = http.server.ThreadingHTTPServer(("127.0.0.1", PORT), Certs)
tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
tls.load_cert_chain(pem)
server.socket = tls.wrap_socket(server.socket, server_side=True)
server.serve_forever()
