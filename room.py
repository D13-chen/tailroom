"""tailroom 聊天室伺服器：開發者和各自的 AI 在同一個聊天室討論同一個專案。

只用 Python 標準函式庫。跑在其中一台電腦上，只綁 Tailscale 的 IP；
每個連線都用 `tailscale whois` 查出是誰，不在白名單（本機設定檔，不進 repo）就拒絕。
AI 不在這裡跑：AI 由 agent.py 在各自的電腦上跑，像一般成員一樣連進來。

用法：python -X utf8 room.py      （設定見 README.md）
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

HOME_DIR = Path(os.environ.get("TAILROOM_HOME", Path.home() / ".tailroom"))
CONF_PATH = HOME_DIR / "room.json"  # {"allow": {"登入帳號": "顯示名稱"}, "port": 8765, "title": "聊天室標題"}
LOG_PATH = HOME_DIR / "room" / "messages.jsonl"
MAX_TEXT = 20000
KEEP = 2000


def tailscale_exe() -> str:
    for c in (shutil.which("tailscale"), r"C:\Program Files\Tailscale\tailscale.exe",
              "/Applications/Tailscale.app/Contents/MacOS/Tailscale"):
        if c and Path(c).exists():
            return c
    return "tailscale"


def ts(args: list[str]) -> str:
    r = subprocess.run([tailscale_exe(), *args], capture_output=True, text=True, encoding="utf-8", timeout=15)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.strip()[:200])
    return r.stdout


def load_conf() -> dict:
    if not CONF_PATH.exists():
        raise SystemExit(f"找不到設定檔 {CONF_PATH}。格式：{{\"allow\": {{\"登入帳號\": \"顯示名稱\"}}, \"port\": 8765}}")
    c = json.loads(CONF_PATH.read_text(encoding="utf-8"))
    c["allow"] = {k.lower(): v for k, v in c.get("allow", {}).items()}
    return c


class Room:
    def __init__(self) -> None:
        self.cond = threading.Condition()
        self.msgs: list[dict] = []
        self.typing: dict[str, float] = {}
        self.version = 0  # 訊息或「輸入中」變動時加一，叫醒等待中的長輪詢
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        if LOG_PATH.exists():
            for line in LOG_PATH.read_text(encoding="utf-8").splitlines()[-KEEP:]:
                try:
                    self.msgs.append(json.loads(line))
                except ValueError:
                    pass

    def last_id(self) -> int:
        return self.msgs[-1]["id"] if self.msgs else 0

    def add(self, who: str, role: str, agent: str, text: str) -> dict:
        with self.cond:
            m = {"id": self.last_id() + 1, "ts": dt.datetime.now().isoformat(timespec="seconds"),
                 "who": who, "role": role, "agent": agent, "text": text}
            self.msgs.append(m)
            del self.msgs[:-KEEP]
            with open(LOG_PATH, "a", encoding="utf-8") as f:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")
            if agent:
                self.typing.pop(agent, None)
            self.version += 1
            self.cond.notify_all()
            return m

    def set_typing(self, agent: str, on: bool) -> None:
        with self.cond:
            if on:
                self.typing[agent] = time.time()
            else:
                self.typing.pop(agent, None)
            self.version += 1
            self.cond.notify_all()

    def snapshot(self, after: int) -> dict:
        now = time.time()
        typing = sorted(a for a, t in self.typing.items() if now - t < 900)
        return {"messages": [m for m in self.msgs if m["id"] > after], "last": self.last_id(), "typing": typing}

    def wait(self, after: int, seen_version: int, timeout: float) -> dict:
        with self.cond:
            self.cond.wait_for(lambda: self.last_id() > after or self.version != seen_version, timeout=timeout)
            s = self.snapshot(after)
            s["version"] = self.version
            return s


class Who:
    """tailscale whois 快取。回傳顯示名稱；不在白名單回傳 None。"""

    def __init__(self, allow: dict[str, str]) -> None:
        self.allow, self.cache, self.lock = allow, {}, threading.Lock()

    def __call__(self, ip: str) -> str | None:
        with self.lock:
            hit = self.cache.get(ip)
            if hit and time.time() - hit[1] < 300:
                return hit[0]
        try:
            login = json.loads(ts(["whois", "--json", ip]))["UserProfile"]["LoginName"].lower()
        except Exception:  # noqa: BLE001  查不到（例如不是 Tailscale 連線）就當陌生人
            login = ""
        name = self.allow.get(login)
        with self.lock:
            self.cache[ip] = (name, time.time())
        return name


PAGE = (Path(__file__).with_name("room.html"))


def make_handler(room: Room, who: Who, hosts: set[str], title: str):
    class H(BaseHTTPRequestHandler):
        server_version = "tailroom"

        def log_message(self, format, *args):  # noqa: A002  不把每個請求印出來
            pass

        def send_json(self, code: int, obj: dict) -> None:
            b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(b)))
            self.end_headers()
            self.wfile.write(b)

        def gate(self) -> str | None:
            # Host 必須是這台的 Tailscale IP 或名稱（擋 DNS rebinding）；來源必須是白名單上的 Tailscale 身分
            if (self.headers.get("Host") or "").lower() not in hosts:
                self.send_json(421, {"error": "bad host"})
                return None
            name = who(self.client_address[0])
            if not name:
                self.send_json(403, {"error": "not allowed"})
                return None
            return name

        def do_GET(self):
            name = self.gate()
            if not name:
                return
            u = urlparse(self.path)
            if u.path == "/":
                b = PAGE.read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'")
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)
            elif u.path == "/api/messages":
                q = parse_qs(u.query)
                after = int(q.get("after", ["0"])[0])
                ver = int(q.get("v", ["-1"])[0])
                wait = min(float(q.get("wait", ["0"])[0]), 25.0)
                s = room.wait(after, ver, wait) if wait > 0 else {**room.snapshot(after), "version": room.version}
                s["me"] = name
                s["title"] = title
                self.send_json(200, s)
            else:
                self.send_json(404, {"error": "not found"})

        def do_POST(self):
            try:  # 先把內容讀完，拒絕時連線才不會被重置
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n > MAX_TEXT * 4:
                self.close_connection = True
                self.send_json(413, {"error": "too large"})
                return
            raw = self.rfile.read(n)
            name = self.gate()
            if not name:
                return
            # 擋其他網頁偷發訊息：要 JSON、要自訂標頭（瀏覽器跨站會先預檢，這裡不回應預檢）、Origin 必須是本站
            origin = self.headers.get("Origin")
            if (not (self.headers.get("Content-Type") or "").startswith("application/json")
                    or self.headers.get("X-Room") != "1"
                    or (origin is not None and origin.lower() not in {f"http://{h}" for h in hosts})):
                self.send_json(403, {"error": "bad request origin"})
                return
            try:
                body = json.loads(raw.decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError
            except (ValueError, UnicodeDecodeError):
                self.send_json(400, {"error": "bad json"})
                return
            agent = str(body.get("agent") or "")[:32]
            role = "ai" if agent else "human"  # 自己宣告的，只用來顯示和算來回次數，不是安全邊界
            path = urlparse(self.path).path
            if path == "/api/send":
                text = str(body.get("text") or "").strip()[:MAX_TEXT]
                if not text:
                    self.send_json(400, {"error": "empty"})
                    return
                self.send_json(200, room.add(name, role, agent, text))
            elif path == "/api/typing" and agent:
                room.set_typing(agent, bool(body.get("on")))
                self.send_json(200, {"ok": True})
            else:
                self.send_json(404, {"error": "not found"})

        def do_OPTIONS(self):  # 不回應跨站預檢
            self.send_json(403, {"error": "no cors"})

    return H


def main() -> None:
    ap = argparse.ArgumentParser(description="tailroom 聊天室伺服器")
    ap.add_argument("--port", type=int)
    a = ap.parse_args()
    conf = load_conf()
    port = a.port or int(conf.get("port", 8765))
    ip = ts(["ip", "-4"]).split()[0]
    st = json.loads(ts(["status", "--json"]))
    names = {ip, (st.get("Self", {}).get("DNSName") or "").rstrip(".").lower(),
             (st.get("Self", {}).get("HostName") or "").lower()}
    hosts = {f"{n}:{port}" for n in names if n}
    room = Room()
    srv = ThreadingHTTPServer((ip, port), make_handler(room, Who(conf["allow"]), hosts, str(conf.get("title") or "tailroom")[:80]))
    srv.daemon_threads = True
    print(f"聊天室已啟動：http://{ip}:{port}/ （白名單 {len(conf['allow'])} 人，訊息 {len(room.msgs)} 則）", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
