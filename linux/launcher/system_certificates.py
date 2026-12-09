"""Locate the host CA bundle when frozen OpenSSL was built on another distro."""
from __future__ import annotations

import os
import re
import ssl
from pathlib import Path

# Prefer the distro-managed trust store, so host administrators can update it.
CA_BUNDLES = (
    "/etc/ssl/cert.pem",                            # Arch, Alpine and others
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",  # Fedora/RHEL
    "/etc/pki/tls/cert.pem",                        # Fedora/RHEL
    "/etc/ssl/certs/ca-certificates.crt",           # Debian/Ubuntu, NixOS
    "/etc/ssl/ca-bundle.pem",                       # openSUSE
    "/etc/pki/tls/certs/ca-bundle.crt",            # RHEL/CentOS
)
CA_DIRECTORIES = ("/etc/ssl/certs", "/etc/pki/tls/certs")
HASHED_CERT = re.compile(r"^[0-9a-fA-F]{8}\.[0-9]+$")


def system_ca_bundle() -> str | None:
    """Find a distro bundle unless the user explicitly configured OpenSSL."""
    if "SSL_CERT_FILE" in os.environ or "SSL_CERT_DIR" in os.environ:
        return None
    for name in CA_BUNDLES:
        if Path(name).is_file():
            return name
    return None


def system_ca_directory() -> str | None:
    if "SSL_CERT_FILE" in os.environ or "SSL_CERT_DIR" in os.environ:
        return None
    for name in CA_DIRECTORIES:
        try:
            if any(HASHED_CERT.fullmatch(entry.name) for entry in Path(name).iterdir()):
                return name
        except OSError:
            continue
    return None


def create_ssl_context() -> ssl.SSLContext:
    bundle = system_ca_bundle()
    directory = None if bundle else system_ca_directory()
    if directory:
        return ssl.create_default_context(capath=directory)
    return ssl.create_default_context(cafile=bundle)


def configure_system_certificates() -> None:
    """Configure an independent frozen subprocess to use the host CA bundle."""
    bundle = system_ca_bundle()
    if bundle:
        os.environ["SSL_CERT_FILE"] = bundle
    else:
        directory = system_ca_directory()
        if directory:
            os.environ["SSL_CERT_DIR"] = directory
