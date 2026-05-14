"""
Network scanner and share enumerator.
Runs in a QThread so the UI stays responsive.
"""
from __future__ import annotations
import re
import subprocess
import socket
import concurrent.futures
from dataclasses import dataclass, field
from typing import Optional

from PySide6.QtCore import QObject, Signal


@dataclass
class ShareInfo:
    name: str
    share_type: str
    comment: str = ""


@dataclass
class NasHost:
    hostname: str
    ip: str
    shares: list[ShareInfo] = field(default_factory=list)
    reachable: bool = True
    error: str = ""
    dsm_version: str = ""
    dsm_major: int = 0
    dsm_port: int = 5000
    dsm_https: bool = False


def _run(cmd: list[str], timeout: int = 8) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode, r.stdout, r.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "timeout"
    except FileNotFoundError:
        return -1, "", f"{cmd[0]} not found"


def get_local_subnet() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ".".join(ip.split(".")[:3])
    except Exception:
        return "192.168.1"


def port_open(ip: str, port: int, timeout: float = 1.5) -> bool:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        s.settimeout(timeout)
        result = s.connect_ex((ip, port))
        s.close()
        return result == 0
    except Exception:
        return False


def resolve_hostname(ip: str) -> str:
    try:
        return socket.gethostbyaddr(ip)[0].split(".")[0]
    except Exception:
        return ip


def is_synology(ip: str, hostname: str) -> bool:
    """
    Identify Synology NAS by hostname pattern OR open DSM port.
    Note: patterns are whole-word checked to avoid false matches
    like 'windows-desktop' matching 'ds'.
    """
    name_lower = hostname.lower()
    # These patterns are specific enough to be safe as substring matches
    specific_patterns = ("synology", "diskstation")
    # These need word-boundary style checks
    prefix_patterns = ("ds", "rs", "nas")

    if any(p in name_lower for p in specific_patterns):
        return True
    # Check prefix patterns only at start of hostname or after a separator
    for p in prefix_patterns:
        if re.search(r'(^|[-_])' + p + r'($|[-_\d])', name_lower):
            return True
    # Port 5000/5001 = DSM web UI — strong Synology signal
    return port_open(ip, 5000) or port_open(ip, 5001)


def discover_smb_hosts(subnet: str) -> list[str]:
    """Use nmblookup to find SMB/NetBIOS hosts on subnet."""
    ips: list[str] = []
    rc, out, _ = _run(["nmblookup", "-S", f"{subnet}.0/24"], timeout=15)
    if rc == 0:
        for line in out.splitlines():
            m = re.search(r"(\d+\.\d+\.\d+\.\d+)", line)
            if m:
                ip = m.group(1)
                if ip not in ips and not ip.endswith(".255") and not ip.endswith(".0"):
                    ips.append(ip)
    return ips


def ping_scan(subnet: str) -> list[str]:
    """Ping sweep then filter to hosts with DSM port open."""
    def _ping(ip: str) -> Optional[str]:
        rc, _, _ = _run(["ping", "-c1", "-W1", ip], timeout=2)
        return ip if rc == 0 else None

    ips = [f"{subnet}.{i}" for i in range(1, 255)]
    alive: list[str] = []
    with concurrent.futures.ThreadPoolExecutor(max_workers=50) as ex:
        for r in ex.map(_ping, ips):
            if r:
                alive.append(r)
    return [ip for ip in alive if port_open(ip, 5000) or port_open(ip, 5001)]


def list_shares(ip: str, credentials_file: str = "") -> tuple[list[ShareInfo], str]:
    """
    List shares on a NAS via smbclient.
    credentials_file is user-owned (~/.config/nas_manager/credentials/)
    so smbclient can read it directly — no sudo needed.
    Returns (shares, error_message).
    """
    base = ["smbclient", "-L", f"//{ip}", "--option=client min protocol=SMB2"]

    if credentials_file:
        cmd = base + [f"--authentication-file={credentials_file}"]
    else:
        cmd = base + ["-N"]

    rc, out, err = _run(cmd, timeout=15)

    shares: list[ShareInfo] = []
    in_list = False
    for line in out.splitlines():
        if "Sharename" in line and "Type" in line:
            in_list = True
            continue
        if not in_list:
            continue
        stripped = line.strip()
        # Skip separator lines (-----), empty lines, and footer lines
        if not stripped:
            continue
        if stripped.startswith("-"):
            continue
        if stripped.startswith("SMB1") or stripped.startswith("Reconnecting"):
            continue
        parts = stripped.split()
        if len(parts) >= 2:
            shares.append(ShareInfo(
                name=parts[0],
                share_type=parts[1],
                comment=" ".join(parts[2:]) if len(parts) > 2 else "",
            ))

    error = ""
    if not shares:
        if "sudo: a password is required" in err or "sudo: a terminal is required" in err:
            error = "sudo not configured — run setup.sh to add sudoers rule"
        elif "Unable to open credentials file" in err:
            error = "Cannot read credentials file (permissions)"
        elif "NT_STATUS_LOGON_FAILURE" in err:
            error = "Authentication failed — check credentials"
        elif "NT_STATUS_CONNECTION_REFUSED" in err:
            error = "Connection refused"
        elif "timeout" in err.lower():
            error = "Connection timed out"
        elif err.strip():
            error = err.strip().splitlines()[-1]
        elif rc != 0:
            error = f"smbclient failed (rc={rc})"

    return shares, error


class ScanWorker(QObject):
    host_found   = Signal(object)
    host_updated = Signal(object)
    finished     = Signal()
    status       = Signal(str)

    def __init__(self, known_hosts: list[dict], credentials_map: dict[str, str]):
        super().__init__()
        self._known = known_hosts   # [{"hostname": str, "ip": str}, ...]
        self._creds = credentials_map   # {ip: credentials_file_path}
        self._stop  = False

    def stop(self):
        self._stop = True

    def run(self):
        seen_ips: set[str] = set()

        # Step 1: emit known hosts from DB immediately
        self.status.emit("Loading known hosts…")
        for h in self._known:
            if self._stop:
                break
            self.host_found.emit(NasHost(hostname=h["hostname"], ip=h["ip"]))
            seen_ips.add(h["ip"])

        # Step 2: discover new hosts on network
        subnet = get_local_subnet()
        self.status.emit(f"Scanning {subnet}.0/24…")

        discovered = discover_smb_hosts(subnet)
        self.status.emit(f"nmblookup found {len(discovered)} host(s)…")

        if not discovered:
            self.status.emit("nmblookup found nothing — trying ping scan…")
            discovered = ping_scan(subnet)
            self.status.emit(f"Ping scan found {len(discovered)} candidate(s)…")

        for ip in discovered:
            if self._stop:
                break
            if ip in seen_ips:
                continue
            hostname = resolve_hostname(ip)
            self.status.emit(f"Checking {ip} ({hostname})…")
            if not is_synology(ip, hostname):
                self.status.emit(f"  Skipping {ip} — not a Synology")
                continue
            self.host_found.emit(NasHost(hostname=hostname, ip=ip))
            seen_ips.add(ip)

        # Step 3: enumerate shares on all known + discovered hosts
        all_hosts = list(self._known) + [
            {"hostname": resolve_hostname(ip), "ip": ip}
            for ip in discovered
            if ip not in {h["ip"] for h in self._known} and ip in seen_ips
        ]

        self.status.emit(f"Enumerating shares on {len(all_hosts)} host(s)…")

        for h in all_hosts:
            if self._stop:
                break
            ip    = h["ip"]
            creds = self._creds.get(ip, "")
            self.status.emit(f"Reading shares on {h['hostname']} ({ip})…")

            shares, error = list_shares(ip, credentials_file=creds)
            self.status.emit(
                f"  {h['hostname']}: {len(shares)} share(s)"
                + (f" — {error}" if error else "")
            )

            self.host_updated.emit(NasHost(
                hostname=h["hostname"], ip=ip,
                shares=shares,
                reachable=port_open(ip, 445) or port_open(ip, 5000),
                error=error,
            ))

        self.status.emit("Scan complete")
        self.finished.emit()
