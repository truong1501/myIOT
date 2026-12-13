"""Web login for the Pi page. Factory login admin / admin, not forced to change; the page changes the user name and
the password at the bottom. Stored hashed (PBKDF2) in data/auth.json; deleting that file goes back to admin / admin."""
from __future__ import annotations

import hashlib
import hmac
import json
import logging
import os
import re
import secrets
import threading

log = logging.getLogger("auth")

DEFAULT_USER = "admin"
DEFAULT_PASSWORD = "admin"
PASSWORD_MIN = 4
PASSWORD_MAX = 64
ITERATIONS = 100_000
_USER = re.compile(r"^[!-9;-~]{1,32}$")  # printable ASCII without space or ':' (Basic auth splits at the colon)
_PASSWORD = re.compile(r"^[ -~]*$")


def _hash(password: str, salt: bytes) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS).hex()


def check_new(user: str, password: str | None) -> str | None:
    """Error text (Vietnamese, shown on the page) or None."""
    if not _USER.match(user or ""):
        return "Tên đăng nhập 1–32 ký tự, không dấu, không có dấu cách hay dấu :"
    if password is not None and (not _PASSWORD.match(password) or not PASSWORD_MIN <= len(password) <= PASSWORD_MAX):
        return f"Mật khẩu {PASSWORD_MIN}–{PASSWORD_MAX} ký tự, không dấu"
    return None


class Credentials:
    def __init__(self, path: str):
        self.path = path
        self._lock = threading.Lock()
        self._verified: set[bytes] = set()  # digests of user:password pairs already checked (PBKDF2 is slow on a Pi)
        self._data = self._load()

    def _load(self) -> dict | None:
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if not (_USER.match(data["user"]) and bytes.fromhex(data["salt"]) and len(data["hash"]) == 64):
                raise ValueError("bad fields")
            return data
        except FileNotFoundError:
            return None
        except (OSError, ValueError, KeyError, TypeError) as e:
            log.error("ignoring %s (%s): login is admin / admin", self.path, e)
            return None

    @property
    def user(self) -> str:
        return self._data["user"] if self._data else DEFAULT_USER

    @property
    def factory(self) -> bool:
        """The password is still the factory "admin": the page suggests changing it."""
        return self._data is None or bool(self._data.get("factory"))

    def check(self, user: str, password: str) -> bool:
        user, password = user or "", password or ""
        key = hashlib.sha256(f"{user}\0{password}".encode()).digest()
        with self._lock:
            data = self._data
            if key in self._verified:
                return True
        if data is None:
            ok = hmac.compare_digest(user, DEFAULT_USER) & hmac.compare_digest(password, DEFAULT_PASSWORD)
        else:
            ok = hmac.compare_digest(user.encode(), data["user"].encode()) & hmac.compare_digest(
                _hash(password, bytes.fromhex(data["salt"])), data["hash"])
        if ok:
            with self._lock:
                if self._data is data:  # not changed meanwhile
                    self._verified = {key}
        return ok

    def change(self, user: str, password: str | None) -> None:
        """New user name and/or password (None = keep the password). Raises ValueError with the page's text."""
        error = check_new(user, password)
        if error:
            raise ValueError(error)
        with self._lock:
            old = self._data
            if password is None:
                salt_hex = old["salt"] if old else secrets.token_hex(16)
                digest = old["hash"] if old else _hash(DEFAULT_PASSWORD, bytes.fromhex(salt_hex))
                factory_pass = bool(old.get("factory")) if old else True
            else:
                salt_hex = secrets.token_hex(16)
                digest = _hash(password, bytes.fromhex(salt_hex))
                factory_pass = password == DEFAULT_PASSWORD
            data = {"user": user, "salt": salt_hex, "hash": digest, "factory": factory_pass}
            tmp = self.path + ".tmp"
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(data, f)
            os.replace(tmp, self.path)
            self._data = data
            self._verified = set()
        log.info("web login changed: user %s", user)
