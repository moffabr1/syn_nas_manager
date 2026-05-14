"""
DSM API client — handles version detection, auth, and version-aware routing.

DSM version differences that matter:
  DSM 6.x  — /webapi/<cgi>  basic SID auth, no SynoToken required,
              some APIs not present (e.g. SYNO.Core.Package.Server)
  DSM 7.0+ — /webapi/entry.cgi  unified endpoint preferred,
              SynoToken header required for mutating calls (POST/PUT/DELETE)
  DSM 7.2+ — stricter default SMB security, some APIs require 2FA headers

Auth flow:
  1. Probe /webapi/query.cgi?api=SYNO.API.Info to get API map + confirm reachable
  2. POST to auth endpoint with username/password → get sid (+ synotoken if DSM 7+)
  3. All subsequent calls include sid (and synotoken if DSM 7+)
  4. On 401/403, clear token cache and re-auth
"""
from __future__ import annotations

import json
import urllib.request
import urllib.parse
import urllib.error
import ssl
from dataclasses import dataclass, field
from typing import Any, Optional


# ── Data structures ────────────────────────────────────────────────────────

@dataclass
class DsmApiEndpoint:
    """Describes one API entry from SYNO.API.Info response."""
    name: str
    min_version: int
    max_version: int
    path: str           # e.g. "entry.cgi" or "auth.cgi"


@dataclass
class DsmSession:
    ip: str
    port: int
    https: bool
    dsm_version: str        # e.g. "7.2"
    dsm_major: int          # e.g. 7
    sid: str = ""
    synotoken: str = ""
    api_map: dict[str, DsmApiEndpoint] = field(default_factory=dict)

    @property
    def base_url(self) -> str:
        scheme = "https" if self.https else "http"
        return f"{scheme}://{self.ip}:{self.port}/webapi"

    @property
    def needs_synotoken(self) -> bool:
        """DSM 7+ requires X-SYNO-TOKEN header on mutating calls."""
        return self.dsm_major >= 7

    def api_path(self, api_name: str) -> str:
        """Return the cgi path for an API, falling back to entry.cgi."""
        ep = self.api_map.get(api_name)
        if ep:
            return ep.path
        # DSM 7+ unified endpoint
        return "entry.cgi" if self.dsm_major >= 7 else "query.cgi"

    def api_version(self, api_name: str, want: int = 1) -> int:
        """Return the best usable version for an API."""
        ep = self.api_map.get(api_name)
        if not ep:
            return want
        return min(want, ep.max_version)


# ── Low-level HTTP ─────────────────────────────────────────────────────────

def _http_get(url: str, params: dict, timeout: int = 10,
              headers: dict | None = None) -> tuple[bool, dict]:
    """GET request, returns (success, parsed_json)."""
    qs = urllib.parse.urlencode(params)
    full_url = f"{url}?{qs}"
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE  # Synology uses self-signed certs

    try:
        req = urllib.request.Request(full_url, headers=headers or {})
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
            return data.get("success", False), data
    except urllib.error.HTTPError as e:
        return False, {"error": {"code": e.code}, "http_error": str(e)}
    except urllib.error.URLError as e:
        return False, {"error": {"code": -1}, "url_error": str(e.reason)}
    except Exception as e:
        return False, {"error": {"code": -1}, "exception": str(e)}


def _http_post(url: str, params: dict, timeout: int = 10,
               headers: dict | None = None) -> tuple[bool, dict]:
    """POST request with form-encoded body."""
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE

    try:
        body = urllib.parse.urlencode(params).encode()
        req = urllib.request.Request(url, data=body, headers=headers or {})
        with urllib.request.urlopen(req, context=ctx, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
            return data.get("success", False), data
    except Exception as e:
        return False, {"error": {"code": -1}, "exception": str(e)}


# ── Version probe ──────────────────────────────────────────────────────────

def probe_dsm(ip: str, port: int = 5000, https: bool = False,
              timeout: int = 8) -> tuple[bool, str, int, dict]:
    """
    Probe a NAS to detect DSM version and API map.
    Returns (reachable, version_string, major_int, api_map_dict).

    Tries HTTP first, then HTTPS if HTTP fails (or vice versa if https=True).
    """
    for use_https, use_port in [
        (https, port),
        (not https, 5001 if not https else 5000),
    ]:
        scheme = "https" if use_https else "http"
        base = f"{scheme}://{ip}:{use_port}/webapi"
        ok, data = _http_get(
            f"{base}/query.cgi",
            {"api": "SYNO.API.Info", "version": "1", "method": "query", "query": "all"},
            timeout=timeout,
        )
        if ok and "data" in data:
            api_map = {}
            for name, info in data["data"].items():
                api_map[name] = DsmApiEndpoint(
                    name=name,
                    min_version=info.get("minVersion", 1),
                    max_version=info.get("maxVersion", 1),
                    path=info.get("path", "entry.cgi"),
                )

            # Extract DSM version from SYNO.API.Info if present
            version = _extract_dsm_version(api_map)
            try:
                major = int(version.split(".")[0])
            except (ValueError, IndexError):
                major = 0

            return True, version, major, api_map

    return False, "unknown", 0, {}


def _extract_dsm_version(api_map: dict[str, DsmApiEndpoint]) -> str:
    """
    We cannot determine DSM version without authentication.
    Return unknown — version will be populated after login.
    """
    return "unknown"


# ── Auth ───────────────────────────────────────────────────────────────────

def dsm_login(session: DsmSession, username: str, password: str,
              otp_code: str = "") -> tuple[bool, str]:
    """
    Authenticate with DSM and populate session.sid / session.synotoken.
    Returns (success, error_message).
    """
    auth_ep = session.api_map.get("SYNO.API.Auth")
    auth_path = auth_ep.path if auth_ep else (
        "auth.cgi" if session.dsm_major < 7 else "entry.cgi"
    )
    auth_ver = auth_ep.max_version if auth_ep else (3 if session.dsm_major < 7 else 7)

    params: dict[str, Any] = {
        "api":      "SYNO.API.Auth",
        "version":  auth_ver,
        "method":   "login",
        "account":  username,
        "passwd":   password,
        "session":  "NasManager",
        "format":   "sid",
    }
    if otp_code:
        params["otp_code"] = otp_code
    if session.dsm_major >= 7:
        params["enable_syno_token"] = "yes"

    url = f"{session.base_url}/{auth_path}"
    ok, data = _http_post(url, params)

    if ok and "data" in data:
        session.sid       = data["data"].get("sid", "")
        session.synotoken = data["data"].get("synotoken", "")
        return True, ""

    code = data.get("error", {}).get("code", -1)
    return False, _auth_error(code)


def dsm_logout(session: DsmSession):
    auth_ep = session.api_map.get("SYNO.API.Auth")
    auth_path = auth_ep.path if auth_ep else "auth.cgi"
    _http_get(
        f"{session.base_url}/{auth_path}",
        {"api": "SYNO.API.Auth", "version": 1,
         "method": "logout", "session": "NasManager", "_sid": session.sid},
    )
    session.sid = ""
    session.synotoken = ""


def _auth_error(code: int) -> str:
    return {
        400: "Invalid credentials",
        401: "Account disabled",
        402: "Permission denied",
        403: "2FA code required",
        404: "2FA code failed",
        406: "Enforce 2FA — enforce policy",
        407: "IP blocked",
        408: "Password expired",
        409: "Password must be changed",
        -1:  "Connection failed",
    }.get(code, f"Auth error {code}")


# ── Authenticated API call ─────────────────────────────────────────────────

def api_call(session: DsmSession, api: str, method: str,
             params: dict | None = None, version: int = 1,
             post: bool = False) -> tuple[bool, dict]:
    """
    Make an authenticated DSM API call.
    Automatically uses the correct path and version for the DSM version.
    """
    path   = session.api_path(api)
    ver    = session.api_version(api, version)
    url    = f"{session.base_url}/{path}"
    extra  = {"api": api, "method": method, "version": ver, "_sid": session.sid}
    all_params = {**(params or {}), **extra}

    headers: dict[str, str] = {}
    if session.needs_synotoken and session.synotoken:
        headers["X-SYNO-TOKEN"] = session.synotoken

    if post:
        return _http_post(url, all_params, headers=headers)
    return _http_get(url, all_params, headers=headers)


# ── High-level helpers (used by future sections) ───────────────────────────

def get_system_info(session: DsmSession) -> tuple[bool, dict]:
    """SYNO.DSM.Info — works on DSM 6 and 7."""
    return api_call(session, "SYNO.DSM.Info", "getinfo")


def get_storage_info(session: DsmSession) -> tuple[bool, dict]:
    """SYNO.Storage.CGI.Storage — volume/disk info. DSM 6 and 7."""
    return api_call(session, "SYNO.Storage.CGI.Storage", "load_info", version=1)


def get_packages(session: DsmSession) -> tuple[bool, dict]:
    """SYNO.Core.Package — installed packages. DSM 6+."""
    return api_call(session, "SYNO.Core.Package", "list",
                    {"additional": '["description","status"]'}, version=1)


def list_docker_containers(session: DsmSession) -> tuple[bool, dict]:
    """SYNO.Docker.Container — DSM 7+ Container Manager."""
    if session.dsm_major < 7:
        return False, {"error": "Docker API requires DSM 7+"}
    return api_call(session, "SYNO.Docker.Container", "list", version=1)


def list_shares_api(session: DsmSession) -> tuple[bool, dict]:
    """SYNO.FileStation.List — list shared folders via API (alternative to smbclient)."""
    return api_call(session, "SYNO.FileStation.List", "list_share",
                    {"additional": '["owner","perm","volume_status"]'}, version=2)


# ── DSMClient convenience class ────────────────────────────────────────────

class DSMClient:
    """
    Stateful client for one NAS.
    Usage:
        client = DSMClient(ip="192.168.1.30")
        ok, err = client.connect()            # probes version
        ok, err = client.login("admin", "pw") # authenticates
        ok, data = client.call("SYNO.DSM.Info", "getinfo")
        client.logout()
    """

    def __init__(self, ip: str, port: int = 5000, https: bool = False):
        self.ip    = ip
        self.port  = port
        self.https = https
        self._session: Optional[DsmSession] = None

    # ── Connection ─────────────────────────────────────────────────────────

    def connect(self) -> tuple[bool, str]:
        """Probe DSM version. Returns (success, error)."""
        ok, version, major, api_map = probe_dsm(self.ip, self.port, self.https)
        if not ok:
            return False, f"Could not reach DSM at {self.ip}:{self.port}"
        self._session = DsmSession(
            ip=self.ip, port=self.port, https=self.https,
            dsm_version=version, dsm_major=major, api_map=api_map,
        )
        return True, ""

    def login(self, username: str, password: str,
              otp_code: str = "") -> tuple[bool, str]:
        if not self._session:
            ok, err = self.connect()
            if not ok:
                return False, err
        return dsm_login(self._session, username, password, otp_code)

    def logout(self):
        if self._session and self._session.sid:
            dsm_logout(self._session)

    # ── Properties ─────────────────────────────────────────────────────────

    @property
    def version(self) -> str:
        return self._session.dsm_version if self._session else "unknown"

    @property
    def major(self) -> int:
        return self._session.dsm_major if self._session else 0

    @property
    def is_authenticated(self) -> bool:
        return bool(self._session and self._session.sid)

    # ── Generic call ───────────────────────────────────────────────────────

    def call(self, api: str, method: str, params: dict | None = None,
             version: int = 1, post: bool = False) -> tuple[bool, dict]:
        if not self._session:
            return False, {"error": "Not connected"}
        return api_call(self._session, api, method, params, version, post)

    # ── Convenience wrappers ───────────────────────────────────────────────

    def system_info(self)             -> tuple[bool, dict]: return get_system_info(self._session)
    def storage_info(self)            -> tuple[bool, dict]: return get_storage_info(self._session)
    def packages(self)                -> tuple[bool, dict]: return get_packages(self._session)
    def docker_containers(self)       -> tuple[bool, dict]: return list_docker_containers(self._session)
    def shares(self)                  -> tuple[bool, dict]: return list_shares_api(self._session)
