"""
HTTPS the staff phone trusts, for the scan booth's phone link (app/booth_phone.py; owner, 28 Nov 2026).

A browser opens a camera only in a secure context: https, or localhost. The booth's own screen is localhost; a phone
on the venue Wi-Fi is neither, and the booth PC has no name a public certificate could be issued for. So the booth
is its own certificate authority, made ONCE on the booth PC and installed ONCE on each staff phone (iPhone: a
profile + "full trust"; Android: Settings > Install a certificate > CA certificate):

* **Name-constrained to private IPv4 addresses** (10/8, 172.16/12, 192.168/16) and to the one DNS name nobody can
  own (".invalid", RFC 6761). A phone that trusts this CA trusts it for nothing on the internet: a leaf it signed for
  a bank's address or name fails the phone's own check. RFC 5280: a name type with no constraint at all is
  unconstrained, hence the DNS entry -- an IP-only constraint would have left every DNS name open.
* **Its key never leaves the booth PC** (data/booth-screen/phone-tls/: out of git, out of the kit, untouched by an
  update -- booth_update's MANAGED_* never names it). Not in the kit on purpose: every booth PC makes its own, so a
  copied kit cannot sign for another booth.
* **The leaf is minted at every start** for the PC's current private IPv4 addresses (SANs, no common name: some
  verifiers check a CN as a DNS name against the constraint and would refuse it), 397 days at most (Apple's limit
  for a TLS leaf is 398). A new address from DHCP = restart the booth.

`cryptography` is imported where it is used: a booth kit packed before 28 Nov has none, and the booth must still
start (phone mode then says why it is off).
"""
from __future__ import annotations

import hashlib
import ipaddress
import os
import secrets
import socket
import ssl
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FOLDER = ROOT / "data" / "booth-screen" / "phone-tls"
PRIVATE_NETS = tuple(ipaddress.ip_network(n) for n in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
#: The DNS subtree a constrained CA may sign under: reserved, never resolvable, so in effect none.
DNS_SUBTREE = "invalid"
#: Apple refuses a TLS leaf valid for more than 398 days; one day short of it.
LEAF_DAYS = 397
#: The CA itself (not under the leaf rule). Past the guests' consent (BOOTH_CONSENT_UNTIL, at most 400 days).
CA_DAYS = 5 * 365


def available() -> str | None:
    """None when certificates can be made here; else why not, in Thai, for the staff.

    "Not in the kit" and "in the kit but will not load" are told apart (28 Nov: the booth's check said "no
    cryptography" on a folder the new full kit had been unzipped over -- the one line could not say which, and the
    fixes differ: the full kit once, or the unzip finished / redone / unblocked). The import's own words go with the
    second, as the camera card names the browser's error."""
    try:
        import cryptography  # noqa: F401
        from cryptography import x509  # noqa: F401
    except ImportError as exc:
        import importlib.util

        try:
            there = importlib.util.find_spec("cryptography") is not None
        except (ImportError, ValueError):
            there = False
        if not there:
            return ("ไม่มีแพ็กเกจ cryptography ในชุดตู้นี้ — ต้องลงชุดตู้เต็มรุ่นใหม่ (USB) ครั้งเดียว "
                    "(ชุดอัปเดตเล็กไม่ใส่แพ็กเกจใหม่)")
        return ("มีแพ็กเกจ cryptography แต่โหลดไม่ได้ (%s) — ไฟล์ในโฟลเดอร์ตู้ไม่ครบหรือถูกบล็อก: ปิดตู้ แตกชุดตู้เต็มทับอีกครั้ง"
                "ให้เสร็จก่อนเปิดตู้" % " ".join(str(exc).split())[:200])
    return None


def is_private(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return addr.version == 4 and any(addr in net for net in PRIVATE_NETS)


def lan_ipv4() -> list[str]:
    """This PC's private IPv4 addresses, the one with the default route first (on a booth PC, its Wi-Fi). The
    standard library only: no psutil in the kit. The UDP connect sends nothing; it asks the routing table."""
    found: list[str] = []
    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            probe.connect(("192.0.2.1", 9))           # TEST-NET-1: never answered, only routed
            found.append(probe.getsockname()[0])
        finally:
            probe.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(info[4][0])
    except OSError:
        pass
    out: list[str] = []
    for ip in found:
        if is_private(ip) and ip not in out:
            out.append(ip)
    return out


def _now() -> datetime:
    return datetime.now(timezone.utc)


class CAProblem(ValueError):
    """The CA files in the folder are not this booth's own kind of CA (or cannot be read): nothing is served with
    them, and nothing is made over them either (review 28 Nov: a local account could put an unconstrained CA there,
    which the booth would then have handed to every phone). The staff fix it by hand, as the message says (Thai)."""


def _system32(name: str) -> str:
    return os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32", name)


def _run(*cmd: str) -> subprocess.CompletedProcess | None:
    try:
        return subprocess.run(list(cmd), capture_output=True, timeout=20,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return None


def _my_sid() -> str | None:
    out = _run(_system32("whoami.exe"), "/user", "/fo", "csv", "/nh")
    if out is None or out.returncode != 0:
        return None
    sid = out.stdout.decode("ascii", "replace").strip().split(",")[-1].strip().strip('"')
    return sid if sid.startswith("S-1-") else None


def restrict(folder: Path) -> str | None:
    """The CA's folder for this Windows account and SYSTEM only, nothing inherited (review 28 Nov: on a booth PC the
    kit's folder inherits Users: read and Authenticated Users: modify, and os.open's 0o600 means nothing on Windows --
    any local account could read the key). Its files take the folder's ACL (`/reset`). None = done (0o700 where the
    OS has modes); else why not, in Thai."""
    folder.mkdir(parents=True, exist_ok=True)
    if sys.platform != "win32":
        os.chmod(folder, 0o700)
        return None
    sid = _my_sid()
    if sid is None:
        return "อ่านบัญชีผู้ใช้ของเครื่องไม่ได้ (whoami) — ปิดสิทธิ์โฟลเดอร์ใบรับรองให้เหลือบัญชีนี้ไม่ได้"
    out = _run(_system32("icacls.exe"), str(folder), "/inheritance:r",
               "/grant:r", "*%s:(OI)(CI)F" % sid, "/grant:r", "*S-1-5-18:(OI)(CI)F")
    if out is None or out.returncode != 0:
        return "ตั้งสิทธิ์โฟลเดอร์ %s ไม่ได้ (icacls)" % folder
    for f in folder.iterdir():                 # icacls takes one name per call
        if f.is_file():
            out = _run(_system32("icacls.exe"), str(f), "/reset")
            if out is None or out.returncode != 0:
                return "ตั้งสิทธิ์ไฟล์ %s ไม่ได้ (icacls)" % f
    return None


def _write_private(path: Path, data: bytes) -> None:
    """A key file, into a folder `restrict` has closed first: on Windows that ACL is the protection (0o600 is honoured
    only where the OS has modes)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".%s.tmp" % secrets.token_hex(4))
    fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)


def permitted_subtrees():
    """Every name type a phone checks, and the one each may use: private IPv4 addresses; for DNS, e-mail and URI only
    the reserved "invalid" (RFC 6761), i.e. nothing. RFC 5280: a name type with no constraint at all is unconstrained
    -- an IP-only constraint left every DNS name open, and a DNS + IP one still let OpenSSL 3.5 accept a leaf with
    an e-mail or a URI name (review 28 Nov, measured)."""
    from cryptography import x509

    return ([x509.IPAddress(net) for net in PRIVATE_NETS]
            + [x509.DNSName(DNS_SUBTREE), x509.RFC822Name(DNS_SUBTREE), x509.UniformResourceIdentifier(DNS_SUBTREE)])


def ca_problem(key, cert) -> str | None:
    """None when (key, cert) is exactly this booth's kind of CA; else what is wrong, in Thai. Checked on every load:
    the files sit on a disk another account may have written to, and what passes here is what every phone is handed."""
    from cryptography import x509
    from cryptography.x509.oid import ExtendedKeyUsageOID

    try:
        if cert.public_key().public_numbers() != key.public_key().public_numbers():
            return "กุญแจกับใบรับรองไม่คู่กัน"
        if cert.issuer != cert.subject:
            return "ไม่ใช่ใบรับรองหลัก (self-signed)"
        ext = cert.extensions
        bc = ext.get_extension_for_class(x509.BasicConstraints)
        if not (bc.critical and bc.value.ca and bc.value.path_length == 0):
            return "basicConstraints ไม่ใช่ CA:TRUE pathlen:0 (critical)"
        ku = ext.get_extension_for_class(x509.KeyUsage)
        v = ku.value
        if not (ku.critical and v.key_cert_sign and v.crl_sign) or v.digital_signature or v.key_encipherment:
            return "keyUsage ไม่ใช่ keyCertSign + cRLSign (critical)"
        nc = ext.get_extension_for_class(x509.NameConstraints)
        want = sorted(map(repr, permitted_subtrees()))
        have = sorted(map(repr, nc.value.permitted_subtrees or []))
        if not nc.critical or have != want or nc.value.excluded_subtrees:
            return "nameConstraints ไม่ใช่แบบของตู้ (เฉพาะที่อยู่ LAN)"
        if list(ext.get_extension_for_class(x509.ExtendedKeyUsage).value) != [ExtendedKeyUsageOID.SERVER_AUTH]:
            return "extendedKeyUsage ไม่ใช่ serverAuth อย่างเดียว"
    except x509.ExtensionNotFound as exc:
        return "ไม่มี extension %s" % exc.oid.dotted_string
    except (ValueError, TypeError, AttributeError) as exc:
        return "อ่านไม่ได้ (%s)" % type(exc).__name__
    if cert.not_valid_after_utc <= _now() + timedelta(days=LEAF_DAYS):
        return "หมดอายุภายใน %d วัน" % LEAF_DAYS
    return None


def ensure_ca(folder: Path = FOLDER):
    """(key, certificate) of this booth's own CA: read and checked (`ca_problem`), or made once when neither file is
    there. A pair that is there but is not ours, cannot be read, or one file without the other is NOT made again:
    CAProblem (one somebody else put there is not ours to sign with; and remaking ours silently would leave every
    phone that installed it unable to connect, with nobody told why). The folder is closed to other accounts
    (`restrict`) before anything in it is read or written."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    why = restrict(folder)
    if why:
        raise CAProblem(why)
    key_file, cert_file = folder / "ca-key.pem", folder / "ca.pem"
    fix = "ลบโฟลเดอร์ %s แล้วเปิดตู้ใหม่ (โทรศัพท์ทุกเครื่องต้องติดตั้งใบรับรองใหม่)" % folder
    if key_file.exists() or cert_file.exists():
        try:
            key = serialization.load_pem_private_key(key_file.read_bytes(), password=None)
            cert = x509.load_pem_x509_certificate(cert_file.read_bytes())
        except (OSError, ValueError, TypeError) as exc:
            raise CAProblem("ใบรับรองหลักของตู้อ่านไม่ได้ (%s) — %s" % (type(exc).__name__, fix)) from None
        problem = ca_problem(key, cert)
        if problem:
            raise CAProblem("ใบรับรองหลักของตู้ไม่ตรงแบบ: %s — %s" % (problem, fix))
        return key, cert
    key = ec.generate_private_key(ec.SECP256R1())
    tag = secrets.token_hex(3).upper()
    name = x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Emma scan booth"),
                      x509.NameAttribute(NameOID.COMMON_NAME, "Emma scan booth CA %s (staff phone link only)" % tag)])
    start = _now() - timedelta(hours=1)
    cert = (x509.CertificateBuilder()
            .subject_name(name).issuer_name(name).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(start + timedelta(days=CA_DAYS))
            .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=False, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=True,
                                         crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.NameConstraints(permitted_subtrees=permitted_subtrees(), excluded_subtrees=None),
                           critical=True)
            # serverAuth only: verifiers that read a CA's EKU as a limit (Apple, Chrome, OpenSSL) let it vouch for
            # nothing but a TLS server -- no code signing, no e-mail.
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(key, hashes.SHA256()))
    _write_private(key_file, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                               serialization.NoEncryption()))
    _write_private(cert_file, cert.public_bytes(serialization.Encoding.PEM))
    return key, cert


def mint_leaf(ca_key, ca_cert, ips: list[str]):
    """(key, certificate) for this start: the given IPv4 addresses, signed by the booth's CA."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    if not ips:
        raise ValueError("no address to certify")
    key = ec.generate_private_key(ec.SECP256R1())
    start = _now() - timedelta(hours=1)
    cert = (x509.CertificateBuilder()
            .subject_name(x509.Name([x509.NameAttribute(NameOID.ORGANIZATION_NAME, "Emma scan booth phone link")]))
            .issuer_name(ca_cert.subject).public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(start).not_valid_after(start + timedelta(days=LEAF_DAYS))
            .add_extension(x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip)) for ip in ips]),
                           critical=False)
            .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
            .add_extension(x509.KeyUsage(digital_signature=True, content_commitment=False, key_encipherment=False,
                                         data_encipherment=False, key_agreement=False, key_cert_sign=False,
                                         crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
            .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
            .sign(ca_key, hashes.SHA256()))
    return key, cert


def fingerprint(cert) -> str:
    """SHA-256 of the certificate as iPhone and Android show it (Settings > ... > the certificate's details)."""
    from cryptography.hazmat.primitives import serialization

    digest = hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()
    return ":".join(digest[i:i + 2] for i in range(0, len(digest), 2))


def ca_der(cert) -> bytes:
    from cryptography.hazmat.primitives import serialization

    return cert.public_bytes(serialization.Encoding.DER)


def server_context(folder: Path, ips: list[str]):
    """(ssl context for the phone listener, CA certificate). The leaf's key is written for `load_cert_chain` (it
    takes files only) beside the CA's and replaced at every start."""
    from cryptography.hazmat.primitives import serialization

    ca_key, ca_cert = ensure_ca(folder)
    key, cert = mint_leaf(ca_key, ca_cert, ips)
    leaf_file, leaf_key_file = folder / "leaf.pem", folder / "leaf-key.pem"
    _write_private(leaf_key_file, key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                                                    serialization.NoEncryption()))
    _write_private(leaf_file, cert.public_bytes(serialization.Encoding.PEM))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(str(leaf_file), str(leaf_key_file))
    return ctx, ca_cert
