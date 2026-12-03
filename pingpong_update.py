"""Self-update for the PingPong lamp (n1mm_lamps.exe).

Releases come from GitHub (s55oo/N1MMPingPong). Installing a version:

1. download the release's n1mm_lamps.exe next to the running exe as
   "<name>.download", check its size and SHA-256 against the release;
2. rename the running exe to "<name>.v<current>.exe" (Windows allows
   renaming a running exe) - this is the backup used by "Revert";
3. move the download into place and start it; the old process exits.

Only one backup is kept. Settings live in pingpong.ini next to the exe.
Updating works only for the frozen exe, not when running from source.
"""

import configparser
import glob
import hashlib
import json
import os
import re
import subprocess
import time
import sys
import urllib.request

REPO = "s55oo/N1MMPingPong"
API_URL = "https://api.github.com/repos/{}/releases".format(REPO)
ASSET_NAME = "n1mm_lamps.exe"
SUMS_NAME = "SHA256SUMS.txt"
SETTINGS_FILE = "pingpong.ini"
TIMEOUT = 20


def is_frozen():
    return bool(getattr(sys, "frozen", False))


def exe_path():
    """The exe to update: always the main name, e.g. n1mm_lamps.exe.

    If the lamp was started from a kept backup (n1mm_lamps.v1.6.exe), the
    update must still go into n1mm_lamps.exe, not into the backup.
    """
    path = os.path.abspath(sys.executable)
    folder, name = os.path.split(path)
    main = re.sub(r"(\.v\d+(\.\d+)*)+\.exe$", ".exe", name, flags=re.IGNORECASE)
    return os.path.join(folder, main)


def parse_version(text):
    """'v1.10' -> (1, 10); returns () when there is no number."""
    return tuple(int(n) for n in re.findall(r"\d+", text or ""))


def _request(url):
    return urllib.request.Request(
        url,
        headers={
            "User-Agent": "PingPong-updater",
            "Accept": "application/vnd.github+json",
        },
    )


def fetch_releases(asset_name=ASSET_NAME):
    """Published releases that carry the exe, newest version first.

    asset_name: which exe of the release (n1mm_lamps.exe, or
    pingpong_overview.exe for PingPong Overview).

    Each item: {"version", "tag", "name", "url", "size", "sha256", "sums_url",
    "date"}. sha256 is GitHub's own digest of the file ("" if GitHub has
    none); sums_url is the release's SHA256SUMS.txt ("" if none).
    Raises OSError / ValueError on network or format problems.
    """
    with urllib.request.urlopen(_request(API_URL), timeout=TIMEOUT) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    releases = []
    for rel in data:
        if rel.get("draft") or rel.get("prerelease"):
            continue
        tag = rel.get("tag_name") or ""
        if not parse_version(tag):
            continue
        sums_url = ""
        for asset in rel.get("assets") or []:
            if asset.get("name") == SUMS_NAME:
                sums_url = asset.get("browser_download_url") or ""
        for asset in rel.get("assets") or []:
            if asset.get("name") != asset_name:
                continue
            digest = asset.get("digest") or ""
            releases.append(
                {
                    "version": tag.lstrip("vV"),
                    "tag": tag,
                    "name": asset_name,
                    "url": asset.get("browser_download_url"),
                    "sums_url": sums_url,
                    "size": asset.get("size") or 0,
                    "sha256": digest[7:].lower()
                    if digest.startswith("sha256:")
                    else "",
                    "date": (rel.get("published_at") or "")[:10],
                }
            )
            break
    releases.sort(key=lambda r: parse_version(r["version"]), reverse=True)
    return releases


def parse_sums(text):
    """SHA256SUMS.txt ("<hash> *<file>" or "<hash>  <file>") -> {file: hash}."""
    sums = {}
    for line in (text or "").splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and re.fullmatch(r"[0-9a-fA-F]{64}", parts[0]):
            sums[parts[1].lstrip("*").strip()] = parts[0].lower()
    return sums


UPDATE_LOG = "pingpong_updates.log"  # next to the exe: one line per verified download


def expected_sha256(release):
    """The SHA-256 the download must have: GitHub's digest and/or the
    release's SHA256SUMS.txt. If both exist they must agree; if neither can be
    had, nothing is installed (an unchecked file is never run)."""
    expected = release.get("sha256") or ""
    if release.get("sums_url"):
        try:
            with urllib.request.urlopen(_request(release["sums_url"]), timeout=TIMEOUT) as resp:
                listed = parse_sums(resp.read(65536).decode("utf-8", "replace")).get(
                    release.get("name") or ASSET_NAME, "")
        except OSError:
            listed = ""  # GitHub's digest (if any) still protects the download
        if listed and expected and listed != expected:
            raise ValueError("SHA256SUMS.txt and GitHub disagree - not installed")
        expected = expected or listed
        release["_checked_by"] = " + ".join(
            name for name, ok in (("GitHub", release.get("sha256")), ("SHA256SUMS.txt", listed)) if ok)
    else:
        release["_checked_by"] = "GitHub" if expected else ""
    if not expected:
        raise ValueError("no SHA-256 checksum published for this release (neither GitHub's "
                         "digest nor SHA256SUMS.txt) - not installed")
    return expected


def newer_release(releases, current):
    if releases and parse_version(releases[0]["version"]) > parse_version(current):
        return releases[0]
    return None


def download(release, target_exe, progress=None):
    """Download and verify; returns the path of the verified file."""
    expected = expected_sha256(release)
    part = target_exe + ".download"
    sha = hashlib.sha256()
    done = 0
    try:
        with urllib.request.urlopen(_request(release["url"]), timeout=TIMEOUT) as resp, open(
            part, "wb"
        ) as out:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                out.write(chunk)
                sha.update(chunk)
                done += len(chunk)
                if progress:
                    progress(done, release["size"])
        if release["size"] and done != release["size"]:
            raise ValueError(
                "download incomplete ({} of {} bytes)".format(done, release["size"])
            )
        if sha.hexdigest() != expected:
            raise ValueError("checksum mismatch - download corrupted or changed - not installed")
        with open(part, "rb") as fh:
            if fh.read(2) != b"MZ":
                raise ValueError("downloaded file is not a Windows program")
    except Exception as exc:
        _remove(part)
        _note(target_exe, release, "REFUSED", str(exc))
        raise
    _note(target_exe, release, "SHA-256 OK", "{} ({})".format(expected, release.get("_checked_by", "")))
    return part


def _note(target_exe, release, result, detail):
    """Append to pingpong_updates.log next to the exe (never stops an update)."""
    try:
        line = "{}  {} v{}  {}  {}\n".format(
            time.strftime("%Y-%m-%d %H:%M:%S"), release.get("name") or os.path.basename(target_exe),
            release.get("version", "?"), result, " ".join(str(detail).split())[:300])
        with open(os.path.join(os.path.dirname(target_exe) or ".", UPDATE_LOG), "a",
                  encoding="utf-8") as fh:
            fh.write(line)
    except OSError:
        pass


def _remove(path):
    try:
        os.remove(path)
    except OSError:
        pass


def _stem(target_exe):
    return os.path.splitext(target_exe)[0]


def backup_path(target_exe, version):
    return "{}.v{}.exe".format(_stem(target_exe), version)


def find_backup(target_exe):
    """(version, path) of the backup kept by the last switch, or None."""
    found = []
    for path in glob.glob(glob.escape(_stem(target_exe)) + ".v*.exe"):
        match = re.search(r"\.v([\d.]+)\.exe$", path, re.IGNORECASE)
        if match:
            found.append((os.path.getmtime(path), match.group(1), path))
    if not found:
        return None
    found.sort()
    return found[-1][1], found[-1][2]


def _drop_old_backups(target_exe, keep=None):
    for path in glob.glob(glob.escape(_stem(target_exe)) + ".v*.exe"):
        if keep is None or os.path.normcase(path) != os.path.normcase(keep):
            _remove(path)


def swap_in(target_exe, current_version, new_file):
    """Put new_file in place of target_exe, keeping the current as backup.

    Works while target_exe is running. new_file is consumed (moved).
    """
    if not os.path.exists(target_exe):
        # Nothing to back up (e.g. started from a backup copy only).
        os.replace(new_file, target_exe)
        return None
    backup = backup_path(target_exe, current_version)
    _drop_old_backups(target_exe)
    os.replace(target_exe, backup)
    try:
        os.replace(new_file, target_exe)
    except OSError:
        os.replace(backup, target_exe)
        raise
    # Keep the backup's date = time of the switch, so it is "the previous".
    try:
        os.utime(backup, None)
    except OSError:
        pass
    return backup


def revert(target_exe, current_version):
    """Swap the running exe with the kept backup. Returns backup version."""
    found = find_backup(target_exe)
    if not found:
        raise OSError("no previous version is kept in this folder")
    version, path = found
    tmp = target_exe + ".revert"
    os.replace(path, tmp)
    try:
        swap_in(target_exe, current_version, tmp)
    except OSError:
        os.replace(tmp, path)
        raise
    return version


def relaunch(target_exe, args, after_update=True):
    """Start target_exe as a fresh, independent process."""
    env = dict(os.environ)
    # PyInstaller >= 6.9: make the child unpack itself instead of reusing
    # this (soon deleted) process's temp folder.
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    # Tells the new lamp to wait for this one to close (single instance).
    # An environment variable, so older versions simply ignore it.
    if after_update:
        env["PINGPONG_AFTER_UPDATE"] = "1"
    for key in list(env):
        if key.startswith("_PYI_") or key == "_MEIPASS2":
            env.pop(key)
    flags = 0
    if sys.platform == "win32":
        flags = 0x00000008 | 0x00000200  # DETACHED_PROCESS | NEW_PROCESS_GROUP
    subprocess.Popen(
        [target_exe] + list(args),
        env=env,
        cwd=os.path.dirname(target_exe),
        close_fds=True,
        creationflags=flags,
    )


def cleanup_leftovers(target_exe):
    for suffix in (".download", ".revert"):
        _remove(target_exe + suffix)


class Settings:
    def __init__(self, folder):
        self.path = os.path.join(folder, SETTINGS_FILE)
        self.cfg = configparser.ConfigParser()
        try:
            self.cfg.read(self.path, encoding="utf-8")
        except (OSError, configparser.Error):
            pass
        if not self.cfg.has_section("update"):
            self.cfg.add_section("update")

    def get(self, key, default):
        try:
            return self.cfg.getboolean("update", key, fallback=default)
        except ValueError:
            return default

    def set(self, key, value):
        self.cfg.set("update", key, "yes" if value else "no")
        self._save()

    def get_text(self, section, key, default=""):
        return self.cfg.get(section, key, fallback=default)

    def set_text(self, section, key, value):
        if not self.cfg.has_section(section):
            self.cfg.add_section(section)
        self.cfg.set(section, key, value)
        self._save()

    def _save(self):
        try:
            with open(self.path, "w", encoding="utf-8") as fh:
                self.cfg.write(fh)
        except OSError:
            pass
