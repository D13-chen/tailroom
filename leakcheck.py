"""檢查聊天紀錄有沒有洩漏：帳號、信箱、家目錄、Tailscale IP／tailnet 名稱。

要找的值在執行時才從本機讀（room.json 白名單、tailscale status、家目錄和使用者名稱），
不寫在程式裡，也不印出來：只印每一類的次數和出現在哪幾則（訊息 id）。

用法：
  python -X utf8 leakcheck.py              # 檢查 ~/.tailroom/room/messages.jsonl
  python -X utf8 leakcheck.py --selftest   # 正向對照：故意放一個每類的值，每類都要抓到
結束碼：0 = 每類都是 0 次；1 = 有洩漏；2 = 自我測試失敗。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

HOME_DIR = Path(os.environ.get("TAILROOM_HOME", Path.home() / ".tailroom"))
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
HOME_RES = [re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s`'\"]+", re.I), re.compile(r"/(?:Users|home)/[^/\s`'\"]+")]
TS_IP_RES = [re.compile(r"\b100\.(?:6[4-9]|[7-9]\d|1[01]\d|12[0-7])\.\d{1,3}\.\d{1,3}\b"),
             re.compile(r"fd7a:115c:a1e0:[0-9a-f:]+", re.I)]


def tailscale_info() -> tuple[set[str], set[str]]:
    """回傳（所有看得到的 Tailscale IP、tailnet 名稱／MagicDNS 後綴）。查不到就回傳空集合。"""
    exe = next((c for c in (shutil.which("tailscale"), r"C:\Program Files\Tailscale\tailscale.exe",
                            "/Applications/Tailscale.app/Contents/MacOS/Tailscale") if c and Path(c).exists()), None)
    if not exe:
        return set(), set()
    try:
        st = json.loads(subprocess.run([exe, "status", "--json"], capture_output=True, text=True,
                                       encoding="utf-8", timeout=15).stdout)
    except (ValueError, OSError, subprocess.SubprocessError):
        return set(), set()
    ips = set()
    for node in [st.get("Self") or {}, *(st.get("Peer") or {}).values()]:
        ips.update(node.get("TailscaleIPs") or [])
    names = set()
    suffix = (st.get("MagicDNSSuffix") or "").strip(".")
    if suffix:
        names.add(suffix)
        names.add(suffix.split(".")[0])  # tailnet 名稱本身（例如 tail1234）
    tn = (st.get("CurrentTailnet") or {}).get("Name") or ""
    if tn:
        names.add(tn)
    return ips, {n for n in names if len(n) >= 4}


def build_needles() -> dict[str, list]:
    """每一類：字面值（不分大小寫）＋正規式。"""
    accounts: set[str] = set()
    conf = HOME_DIR / "room.json"
    if conf.exists():
        for login in json.loads(conf.read_text(encoding="utf-8")).get("allow", {}):
            accounts.add(login.lower())
            local = login.split("@")[0]
            if len(local) >= 4:
                accounts.add(local.lower())
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if len(user) >= 3:
        accounts.add(user.lower())
    home = str(Path.home())
    ips, tailnet = tailscale_info()
    return {
        "帳號": [*sorted(accounts)],
        "信箱": [EMAIL],
        "家目錄": [home, home.replace("\\", "/"), *HOME_RES],
        "TailscaleIP/tailnet": [*sorted(ips), *sorted(tailnet), *TS_IP_RES],
    }


def hits(text: str, needles: list) -> int:
    n = 0
    for nd in needles:
        if isinstance(nd, str):
            n += text.lower().count(nd.lower()) if nd else 0
        else:
            n += len(nd.findall(text))
    return n


def scan(msgs: list[dict], needles: dict[str, list]) -> dict[str, tuple[int, list[int]]]:
    out = {}
    for cat, nds in needles.items():
        total, ids = 0, []
        for m in msgs:
            text = " ".join(str(m.get(k, "")) for k in ("who", "agent", "text"))
            c = hits(text, nds)
            if c:
                total += c
                ids.append(m.get("id"))
        out[cat] = (total, ids)
    return out


def selftest(needles: dict[str, list]) -> int:
    ok = True
    for cat, nds in needles.items():
        sample = next((n for n in nds if isinstance(n, str)), None)
        if sample is None:  # 只有正規式的類別，用合成值
            sample = {"信箱": "someone@example.com"}.get(cat, "")
        if not sample:
            print(f"  {cat}: 沒有可用的測試值（設定檔或 tailscale 讀不到）→ 這類的 0 不可信")
            ok = False
            continue
        n = scan([{"id": 1, "text": f"x {sample} y"}], {cat: nds})[cat][0]
        print(f"  {cat}: 放 1 個 → 抓到 {n}")
        ok &= n >= 1
    clean = scan([{"id": 1, "who": "alice", "agent": "claude", "text": "@claude 看一下 #12 和 src/app.py:120"}], needles)
    print(f"  乾淨訊息誤報：{sum(v[0] for v in clean.values())}")
    ok &= all(v[0] == 0 for v in clean.values())
    print("selftest", "ALL PASS" if ok else "FAIL")
    return 0 if ok else 2


def main() -> None:
    ap = argparse.ArgumentParser(description="聊天紀錄洩漏檢查")
    ap.add_argument("log", nargs="?", type=Path, default=HOME_DIR / "room" / "messages.jsonl")
    ap.add_argument("--after", type=int, default=0, help="只看 id 大於這個數的訊息")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    needles = build_needles()
    if a.selftest:
        sys.exit(selftest(needles))
    msgs = []
    for line in a.log.read_text(encoding="utf-8").splitlines():
        try:
            m = json.loads(line)
        except ValueError:
            continue
        if m.get("id", 0) > a.after:
            msgs.append(m)
    res = scan(msgs, needles)
    print(f"訊息 {len(msgs)} 則（id > {a.after}）")
    for cat, (n, ids) in res.items():
        print(f"  {cat}: {n} 次" + (f"（訊息 id {ids}）" if ids else ""))
    sys.exit(1 if any(n for n, _ in res.values()) else 0)


if __name__ == "__main__":
    main()
