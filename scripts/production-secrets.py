"""Generate a new 0600 Compose environment file; never overwrite or print secrets."""
import argparse
import base64
import getpass
import os
from pathlib import Path
import secrets
import subprocess

def quote(value):
    if "'" in value or "\r" in value:
        raise ValueError("Unsupported character in secret; check the input.")
    return "'" + value + "'"

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=Path(".env.production.local"))
    args = parser.parse_args()
    if args.output.exists():
        raise SystemExit("Refusing to overwrite existing production secrets.")
    client_id = input("Production Google Web client ID: ").strip()
    client_secret = getpass.getpass("Production Google Web client secret: ").strip()
    if not client_id.endswith(".apps.googleusercontent.com") or not client_secret:
        raise SystemExit("Enter the approved production OAuth Web client credentials.")
    values = dict(POSTGRES_PASSWORD=secrets.token_hex(32),
                  REDIS_PASSWORD=secrets.token_hex(32),
                  JWT_SECRET=secrets.token_hex(48),
                  GMAIL_ENCRYPTION_KEY=base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
                  GOOGLE_CLIENT_ID=client_id, GOOGLE_CLIENT_SECRET=client_secret,
                  TLS_DIR="/etc/converra/tls")
    for private_name, public_name in (
        ("INTERNAL_PRINCIPAL_PRIVATE_KEY", "INTERNAL_PRINCIPAL_PUBLIC_KEY"),
        ("BACKGROUND_JOB_SIGNING_PRIVATE_KEY", "BACKGROUND_JOB_VERIFICATION_PUBLIC_KEY"),
        ("OUTBOX_PUBLICATION_AUTH_PRIVATE_KEY", "OUTBOX_PUBLICATION_AUTH_PUBLIC_KEY"),
    ):
        private = subprocess.check_output(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:2048"],
                                          stderr=subprocess.DEVNULL)
        public = subprocess.check_output(["openssl", "pkey", "-pubout"], input=private)
        values[private_name] = private.decode().strip()
        values[public_name] = public.decode().strip()
    content = "".join(f"{key}={quote(value)}\n" for key, value in values.items())
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        file.write(content)
    print("Production secrets written to the requested private file. Back it up securely.")

if __name__ == "__main__":
    main()
