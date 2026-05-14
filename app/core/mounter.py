"""
Mount operations.
Credentials: stored in ~/.config/nas_manager/credentials/ (chmod 600, user-owned).
              Copied to /etc/samba/credentials/ (root-owned) only on persistent mount.
Privileged ops (mount, umount, fstab, root creds copy) go via pkexec.
"""
from __future__ import annotations
import os
import re
import subprocess
import tempfile
from pathlib import Path


# ── Paths ──────────────────────────────────────────────────────────────────

USER_CREDS_DIR  = Path.home() / ".config" / "nas_manager" / "credentials"
SYSTEM_CREDS_DIR = Path("/etc/samba/credentials")
FSTAB_PATH      = Path("/etc/fstab")
MOUNT_BASE      = Path.home() / "mnt" / "nas"


# ── Helpers ────────────────────────────────────────────────────────────────

def _pkexec(cmd: list[str], timeout: int = 15) -> tuple[bool, str]:
    try:
        r = subprocess.run(["pkexec"] + cmd,
                           capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stderr or r.stdout).strip()
    except subprocess.TimeoutExpired:
        return False, "Authentication timed out"
    except FileNotFoundError:
        return False, "pkexec not found"


def _run(cmd: list[str], timeout: int = 10) -> tuple[bool, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return r.returncode == 0, (r.stderr or r.stdout).strip()
    except Exception as e:
        return False, str(e)


def _safe_name(name: str) -> str:
    return re.sub(r"[^a-zA-Z0-9_-]", "_", name.lower())


# ── Credentials ────────────────────────────────────────────────────────────

def user_creds_path(hostname: str) -> str:
    """Path to user-owned credentials file in ~/.config/."""
    return str(USER_CREDS_DIR / _safe_name(hostname))


def system_creds_path(hostname: str) -> str:
    """Path to root-owned credentials file in /etc/samba/credentials/."""
    return str(SYSTEM_CREDS_DIR / _safe_name(hostname))


def write_user_credentials(hostname: str, username: str,
                           password: str) -> tuple[bool, str, str]:
    """
    Write credentials to ~/.config/nas_manager/credentials/<hostname>.
    chmod 600, owned by user. No root needed.
    Returns (success, credentials_path, error).
    """
    try:
        USER_CREDS_DIR.mkdir(parents=True, exist_ok=True)
        path = Path(user_creds_path(hostname))
        path.write_text(f"username={username}\npassword={password}\n")
        path.chmod(0o600)
        return True, str(path), ""
    except Exception as e:
        return False, "", str(e)


def write_system_credentials(hostname: str, username: str,
                             password: str) -> tuple[bool, str, str]:
    """
    Write credentials to /etc/samba/credentials/<hostname> via pkexec.
    Used only for persistent (boot-time) mounts.
    Returns (success, credentials_path, error).
    """
    sys_path = system_creds_path(hostname)
    content  = f"username={username}\npassword={password}\n"

    tmp = tempfile.NamedTemporaryFile(mode="w", delete=False,
                                     suffix=".creds", dir="/tmp")
    try:
        tmp.write(content)
        tmp.close()
        os.chmod(tmp.name, 0o644)  # readable by pkexec child

        script = (
            f"mkdir -p {SYSTEM_CREDS_DIR} && "
            f"cp {tmp.name} {sys_path} && "
            f"chmod 600 {sys_path} && "
            f"chown root:root {sys_path} && "
            f"rm -f {tmp.name}"
        )
        ok, err = _pkexec(["bash", "-c", script])
        return ok, sys_path, err
    except Exception as e:
        return False, "", str(e)
    finally:
        try:
            os.unlink(tmp.name)
        except Exception:
            pass


def read_credentials(creds_path: str) -> tuple[str, str]:
    """Parse a credentials file and return (username, password)."""
    try:
        text = Path(creds_path).read_text()
        username = password = ""
        for line in text.splitlines():
            if line.startswith("username="):
                username = line[9:]
            elif line.startswith("password="):
                password = line[9:]
        return username, password
    except Exception:
        return "", ""


# ── Mount point ────────────────────────────────────────────────────────────

def default_mount_point(share_name: str) -> str:
    return str(MOUNT_BASE / _safe_name(share_name))


# ── Mount options ──────────────────────────────────────────────────────────

def build_mount_options(credentials_path: str) -> str:
    uid = os.getuid()
    gid = os.getgid()
    return f"credentials={credentials_path},uid={uid},gid={gid},iocharset=utf8,nofail"


# ── Mount / unmount ────────────────────────────────────────────────────────

def mount_share(ip: str, share_name: str, mount_point: str,
                credentials_path: str, options: str) -> tuple[bool, str]:
    # Create mount point directory — in ~/mnt/nas/ so no root needed
    try:
        Path(mount_point).mkdir(parents=True, exist_ok=True)
    except Exception as e:
        return False, f"Could not create mount point: {e}"
    return _pkexec([
        "mount", "-t", "cifs",
        f"//{ip}/{share_name}",
        mount_point,
        "-o", options,
    ])


def unmount_share(mount_point: str) -> tuple[bool, str]:
    ok, err = _pkexec(["umount", mount_point])
    if ok:
        # Remove the now-empty mount point directory
        try:
            Path(mount_point).rmdir()
        except Exception:
            pass  # not empty or already gone — that's fine
    return ok, err


# ── fstab ──────────────────────────────────────────────────────────────────

def build_fstab_entry(ip: str, share_name: str, mount_point: str,
                      credentials_path: str, options: str) -> str:
    clean_opts = re.sub(r"credentials=[^,]+,?", "", options).strip(",")
    all_opts   = f"credentials={credentials_path}"
    if clean_opts:
        all_opts += f",{clean_opts}"
    return f"//{ip}/{share_name}  {mount_point}  cifs  {all_opts}  0 0"


def add_fstab_entry(ip: str, share_name: str, mount_point: str,
                    credentials_path: str, options: str) -> tuple[bool, str]:
    entry = build_fstab_entry(ip, share_name, mount_point, credentials_path, options)
    try:
        current = FSTAB_PATH.read_text() if FSTAB_PATH.exists() else ""
    except Exception:
        current = ""

    key   = f"//{ip}/{share_name}"
    lines = [l for l in current.splitlines() if not l.startswith(key)]
    lines.append(entry)
    new_content = "\n".join(lines) + "\n"

    tmp = tempfile.NamedTemporaryFile(mode="w", delete=False, dir="/tmp")
    try:
        tmp.write(new_content)
        tmp.close()
        os.chmod(tmp.name, 0o644)
        ok, err = _pkexec(["bash", "-c",
                           f"cp {tmp.name} {FSTAB_PATH} && rm -f {tmp.name}"])
        return ok, err
    except Exception as e:
        return False, str(e)
    finally:
        try:
            os.unlink(tmp.name)
        except Exception:
            pass


def remove_fstab_entry(ip: str, share_name: str) -> tuple[bool, str]:
    try:
        current = FSTAB_PATH.read_text() if FSTAB_PATH.exists() else ""
    except Exception:
        return False, "Could not read fstab"
    key   = f"//{ip}/{share_name}"
    lines = [l for l in current.splitlines() if not l.startswith(key)]
    new_content = "\n".join(lines) + "\n"

    tmp = tempfile.NamedTemporaryFile(mode="w", delete=False, dir="/tmp")
    try:
        tmp.write(new_content)
        tmp.close()
        os.chmod(tmp.name, 0o644)
        ok, err = _pkexec(["bash", "-c",
                           f"cp {tmp.name} {FSTAB_PATH} && rm -f {tmp.name}"])
        return ok, err
    except Exception as e:
        return False, str(e)
    finally:
        try:
            os.unlink(tmp.name)
        except Exception:
            pass


# ── Mount status ───────────────────────────────────────────────────────────

def get_mounted_shares() -> set[str]:
    ok, out = _run(["findmnt", "-t", "cifs", "-o", "TARGET", "-n"])
    if ok and out.strip():
        return set(out.strip().splitlines())
    try:
        mounts = set()
        for line in Path("/proc/mounts").read_text().splitlines():
            parts = line.split()
            if len(parts) >= 3 and parts[2] == "cifs":
                mounts.add(parts[1])
        return mounts
    except Exception:
        return set()


def is_mounted(mount_point: str) -> bool:
    return mount_point in get_mounted_shares()


def is_in_fstab(ip: str, share_name: str) -> bool:
    try:
        key = f"//{ip}/{share_name}"
        return any(l.startswith(key)
                   for l in FSTAB_PATH.read_text().splitlines())
    except Exception:
        return False
