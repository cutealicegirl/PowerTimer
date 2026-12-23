# -*- coding: utf-8 -*-
"""无交互发布：通过 CredReadW 读取本机 GitHub 凭据，走 REST API 提交源码与 Release 资产。

之所以不调用 git push / gh login：本机历史上曾因凭证管理器多账号弹出账户选择框导致
自动化发布卡住；直接用 CredReadW 读取 git:https://github.com 的 UTF-16LE 凭据并逐次调用
blobs/trees/commits、PATCH ref 与上传资产，既不会弹窗，也能在上传后逐字节核对 sha256。
凭据只存在进程内存中，不写盘、不打印、不进日志。
"""

import base64
import ctypes
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from ctypes import wintypes

import re

BASE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_APP_CS = open(os.path.join(BASE, "src", "PowerTimer.App", "App.xaml.cs"), encoding="utf-8-sig").read()
APP_VERSION = re.search(r'public const string Version = "([0-9.]+)"', _APP_CS).group(1)

OWNER = "cutealicegirl"
REPO = "PowerTimer"
BRANCH = "main"
TAG = "v" + APP_VERSION
SETUP_NAME = "PowerTimer-Setup-%s.exe" % APP_VERSION
SETUP_PATH = os.path.join(BASE, "installer", "output", SETUP_NAME)

EXCLUDE_DIRS = {".git", "__pycache__", ".webview", "runtime", "output",
                "publish", "legacy-python", "bin", "obj", "assets"}
EXCLUDE_FILES = {"config.json", "PowerTimer.log", "wallpaper.jpg"}
EXCLUDE_EXT = {".pyc", ".pyo", ".pdb"}


class CREDENTIAL(ctypes.Structure):
    _fields_ = [
        ("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
        ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
        ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
        ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)),
        ("Persist", wintypes.DWORD), ("AttributeCount", wintypes.DWORD),
        ("Attributes", ctypes.c_void_p), ("TargetAlias", wintypes.LPWSTR),
        ("UserName", wintypes.LPWSTR),
    ]


def read_github_token():
    """读取 git:https://github.com 凭据的 UTF-16LE 明文 token；失败直接抛错，不弹窗。"""
    adv = ctypes.windll.advapi32
    adv.CredReadW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                              ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
    adv.CredReadW.restype = wintypes.BOOL
    ptr = ctypes.POINTER(CREDENTIAL)()
    if not adv.CredReadW("git:https://github.com", 1, 0, ctypes.byref(ptr)):
        raise RuntimeError("未找到 git:https://github.com 凭据（CredReadW 失败）")
    try:
        cred = ptr.contents
        blob = bytes(cred.CredentialBlob[:cred.CredentialBlobSize])
        return blob.decode("utf-16-le").strip()
    finally:
        adv.CredFree(ctypes.cast(ptr, ctypes.c_void_p))


TOKEN = read_github_token()


def api(method, path, payload=None, body_bytes=None, content_type=None,
        host="api.github.com", as_bytes=False, accept="application/vnd.github+json"):
    """统一 REST 调用；body_bytes 用于原始请求体，as_bytes 用于原始响应体。"""
    url = "https://%s%s" % (host, path)
    headers = {
        "Authorization": "Bearer " + TOKEN,
        "Accept": accept,
        "User-Agent": "PowerTimer-Publisher",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    data = body_bytes
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    elif content_type:
        headers["Content-Type"] = content_type
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            body = resp.read()
            if not body:
                return b"" if as_bytes else None
            return body if as_bytes else json.loads(body.decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError("%s %s -> HTTP %s: %s" % (method, path, exc.code, err[:400]))


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def collect_files():
    """收集源码与构建脚本，排除本地运行数据、缓存与体积过大的内置运行时。"""
    result = {}
    for root, dirs, files in os.walk(BASE):
        dirs[:] = sorted(d for d in dirs
                         if d not in EXCLUDE_DIRS and not d.startswith("."))
        for name in sorted(files):
            if name in EXCLUDE_FILES or os.path.splitext(name)[1].lower() in EXCLUDE_EXT:
                continue
            full = os.path.join(root, name)
            rel = os.path.relpath(full, BASE).replace("\\", "/")
            result[rel] = full
    return result


def ensure_repo():
    try:
        return api("GET", "/repos/%s/%s" % (OWNER, REPO))
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise
        return api("POST", "/user/repos", {
            "name": REPO, "private": False,
            "description": "PowerTimer (定时电源) - Windows scheduled power actions",
            "auto_init": False,
        })


def commit_tree(files):
    """按 blobs -> trees -> commits -> PATCH ref 顺序提交，避免交互式 git 登录。"""
    try:
        info = api("GET", "/repos/%s/%s/git/ref/heads/%s" % (OWNER, REPO, BRANCH))
        base_sha = info["object"]["sha"]
        commit = api("GET", "/repos/%s/%s/git/commits/%s" % (OWNER, REPO, base_sha))
        base_tree_sha = commit["tree"]["sha"]
    except RuntimeError as exc:
        # 新建的空仓库连 /git/blobs 也会返回 409；先用 Contents API 写入真实 .gitignore 建立根提交。
        if "HTTP 409" not in str(exc) and "HTTP 404" not in str(exc):
            raise
        api("PUT", "/repos/%s/%s/contents/.gitignore" % (OWNER, REPO), {
            "message": "chore: initialize repository (%s)" % APP_VERSION,
            "content": base64.b64encode(open(files[".gitignore"], "rb").read()).decode("ascii"),
            "branch": BRANCH,
        })
        info = api("GET", "/repos/%s/%s/git/ref/heads/%s" % (OWNER, REPO, BRANCH))
        base_sha = info["object"]["sha"]
        commit = api("GET", "/repos/%s/%s/git/commits/%s" % (OWNER, REPO, base_sha))
        base_tree_sha = commit["tree"]["sha"]
    # 本地 Git blob SHA-1 与远端树逐项比对，内容一致时跳过重复提交。
    remote_tree = api("GET", "/repos/%s/%s/git/trees/%s?recursive=1" % (
        OWNER, REPO, base_tree_sha))["tree"]
    remote_map = {item["path"]: item["sha"] for item in remote_tree
                  if item["type"] == "blob"}
    local_map = {}
    for rel, full in files.items():
        content = open(full, "rb").read()
        local_map[rel] = hashlib.sha1(b"blob %d\0" % len(content) + content).hexdigest()
    if local_map == remote_map:
        return base_sha

    tree_entries = []
    for rel, full in sorted(files.items()):
        content = open(full, "rb").read()
        blob = api("POST", "/repos/%s/%s/git/blobs" % (OWNER, REPO), {
            "content": base64.b64encode(content).decode("ascii"),
            "encoding": "base64",
        })
        tree_entries.append({"path": rel, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    tree = api("POST", "/repos/%s/%s/git/trees" % (OWNER, REPO), {
        "base_tree": base_tree_sha, "tree": tree_entries,
    })
    new_commit = api("POST", "/repos/%s/%s/git/commits" % (OWNER, REPO), {
        "message": "chore: package and publish installer (%s)" % APP_VERSION,
        "tree": tree["sha"], "parents": [base_sha],
    })
    api("PATCH", "/repos/%s/%s/git/refs/heads/%s" % (OWNER, REPO, BRANCH),
        {"sha": new_commit["sha"]})
    return new_commit["sha"]


def ensure_release():
    try:
        return api("GET", "/repos/%s/%s/releases/tags/%s" % (OWNER, REPO, TAG))
    except RuntimeError as exc:
        if "HTTP 404" not in str(exc):
            raise
        return api("POST", "/repos/%s/%s/releases" % (OWNER, REPO), {
            "tag_name": TAG, "name": "PowerTimer " + TAG,
            "body": "PowerTimer %s 安装包；详情见 README。" % TAG,
            "draft": False, "prerelease": False,
        })


def upload_asset(release):
    """同版本迭代时覆盖同名资产，保留历史版本 Release。"""
    local_sha = sha256_file(SETUP_PATH)
    local_size = os.path.getsize(SETUP_PATH)
    for asset in release.get("assets", []):
        if asset["name"] == SETUP_NAME:
            api("DELETE", "/repos/%s/%s/releases/assets/%s" % (OWNER, REPO, asset["id"]))
            break
    with open(SETUP_PATH, "rb") as fh:
        data = fh.read()
    asset = api("POST",
                "/repos/%s/%s/releases/%s/assets?name=%s" % (OWNER, REPO, release["id"], SETUP_NAME),
                body_bytes=data, content_type="application/octet-stream", host="uploads.github.com")
    # 从远端下载资产逐字节核对 sha256，确保上传没有截断或损坏。
    remote = api("GET", "/repos/%s/%s/releases/assets/%s" % (OWNER, REPO, asset["id"]),
                 as_bytes=True, accept="application/octet-stream")
    remote_sha = sha256_bytes(remote)
    if remote_sha != local_sha or len(remote) != local_size:
        raise RuntimeError("远端资产校验失败：local=%s/%d remote=%s/%d" % (
            local_sha, local_size, remote_sha, len(remote)))
    return local_size, local_sha


def main():
    if not os.path.isfile(SETUP_PATH):
        raise RuntimeError("缺少安装包：" + SETUP_PATH)
    ensure_repo()
    files = collect_files()
    print("FILES=%d" % len(files))
    sha = commit_tree(files)
    print("COMMIT=%s" % sha)
    release = ensure_release()
    size, digest = upload_asset(release)
    print("ASSET=%s SIZE=%d SHA256=%s" % (SETUP_NAME, size, digest))
    print("DOWNLOAD=https://github.com/%s/%s/releases/download/%s/%s" % (
        OWNER, REPO, TAG, SETUP_NAME))
    return 0


if __name__ == "__main__":
    sys.exit(main())
