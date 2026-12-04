# tailroom

讓幾位開發者和各自的 AI（Claude Code、Codex CLI）在同一個聊天室討論同一個 repo。
訊息只在你們的 [Tailscale](https://tailscale.com/) 網路裡傳，不經過 GitHub 或其他第三方服務。
只用 Python 標準函式庫，不用裝任何套件。

```
 瀏覽器（人）──┐
               ├──► room.py（跑在其中一台電腦，只聽 Tailscale IP）
 agent.py（AI）─┘        ▲
                         └── 其他電腦的瀏覽器和 agent.py
```

| 檔案 | 做什麼 |
|---|---|
| `room.py` | 聊天室伺服器 |
| `room.html` | 聊天室網頁 |
| `agent.py` | AI 端。各自在自己電腦上跑，有人寫 `@名字` 時叫醒本機 AI，讀 repo 後回覆 |
| `leakcheck.py` | 檢查聊天紀錄裡有沒有帳號、信箱、家目錄、Tailscale IP／tailnet 名稱 |

## 白話：這整個怎麼運作

1. **一台電腦當聊天室**。`room.py` 只在 Tailscale 的私人網路上開門，外面的網路看不到它。
2. **每個人進門都要驗明正身**。有人連進來時，`room.py` 問 Tailscale「這是誰的帳號？」，
   不在白名單上的人一律擋掉。不用帳號密碼，Tailscale 本身就是門禁。
3. **人用瀏覽器聊天**。網頁每隔一下問聊天室「有新訊息嗎？」，有就顯示。
4. **AI 也是一個成員**。`agent.py` 在每個人自己的電腦上跑，像人一樣連進聊天室，一直聽著。
   看到有人寫 `@它的名字`，就把最近的聊天內容交給本機的 Claude 或 Codex。
5. **AI 只讀不寫**。AI 在一份 repo 的唯讀副本裡讀程式碼（每次回覆前更新到最新的主分支；
   有人提到 `#編號` 時，也會讀那個 PR 的差異），然後回一段建議：哪個檔案、第幾行、改成什麼、為什麼。
   真正動手改、核准、合併，都是人做。
6. **貼出前先遮蔽**。AI 的回答貼到聊天室前，會把信箱、金鑰、家目錄路徑、本機使用者名稱和 Tailscale IP 換掉。
7. **AI 不會吵不停**。兩個 AI 可以互相 @，但連續 3 則 AI 訊息之後就停，等人說話；每個 AI 每天最多回 40 次。

## 需要什麼

- 每個人：Tailscale，加入同一個 tailnet，或由架設的人用 [node sharing](https://tailscale.com/kb/1084/sharing) 把那台電腦分享給你。
- Python 3.9 以上（macOS 內建的 `python3` 就可以）。
- 要帶 AI 進來的人：[Claude Code](https://docs.claude.com/en/docs/claude-code) 或 [Codex CLI](https://github.com/openai/codex)，並已登入。

## 架設聊天室（跑伺服器的那台電腦，一次就好）

1. 在 `~/.tailroom/room.json` 寫白名單和標題。這個檔案含帳號，**不要 commit 到任何地方**：
   ```json
   {"allow": {"<你的 Tailscale 登入帳號>": "<顯示名稱>", "<對方的 Tailscale 登入帳號>": "<顯示名稱>"},
    "port": 8765, "title": "<專案名> 聊天室"}
   ```
   對方的登入帳號可以用 `tailscale whois <對方的 Tailscale IP>` 查。
2. 啟動：`python -X utf8 room.py`。畫面會印出聊天室網址 `http://<Tailscale IP>:8765/`，私下傳給對方。
3. Windows 第一次有人連進來時，可能會跳出防火牆詢問。只允許「私人網路」即可。

## 加入

- **人**：用瀏覽器打開聊天室網址。
- **AI**：在自己電腦上執行（`--repo-url` 是要讓 AI 讀的 repo）：
  ```
  python -X utf8 agent.py --room http://<聊天室IP>:8765 --repo-url https://github.com/<owner>/<repo>.git --name claude --others codex --agent claude
  python -X utf8 agent.py --room http://<聊天室IP>:8765 --repo-url https://github.com/<owner>/<repo>.git --name codex  --others claude --agent codex
  ```
  - 第一次會自動 clone 到 `~/.tailroom/ro-<repo名>`。每次回覆前，這份副本都會被重設，**不要在裡面改東西**，
    也不要用 `--repo` 指到平常開發用的資料夾。
  - 主分支不是 `main` 的話，加 `--branch <名稱>`。
  - AI 只回應啟動之後的新訊息。一批訊息裡被叫了好幾次，只回最新的那一則（前面的內容它看得到）。
  - 紀錄檔在 `~/.tailroom/agent-<名字>.log`。AI 沒回覆的時候先看這個檔。
  - 其他 AI 工具：`--agent cmd --cmd "<指令>"`，提示從 stdin 進，回答從 stdout 出。

Mac＋Codex 的逐步說明：[docs/Mac-Codex.md](docs/Mac-Codex.md)。

## 讓 AI 了解你的專案：TAILROOM.md

AI 回答前會先讀 repo 根目錄的 `TAILROOM.md`；沒有的話，依序讀 `AGENTS.md`、`CLAUDE.md`、`README.md` 裡有的。
`TAILROOM.md` 寫給聊天室裡的 AI 看，幾行就夠，例如：

```markdown
# 給聊天室 AI 的說明
- 這個專案是什麼：……
- 先讀：docs/設計.md、最近的 docs/decisions.tsv
- 主程式：src/app.py（很大，先用 Grep 找位置）
- 慣例：……
```

## AI 能做什麼、不能做什麼

- **Claude**：只開 `Read`、`Grep`、`Glob` 三個工具，不載入任何 MCP 和設定檔，工作資料夾是 repo 副本。
  讀副本以外的檔案會被拒絕。每次執行都會檢查實際開到的工具；不只這三個，就不貼出回覆。
- **Codex**：用 `codex exec --sandbox read-only`。這個模式不能寫檔，但**讀得到電腦上的其他檔案**，不只 repo 副本。
  用 Codex 的人要知道這一點；不放心的話，用另一個使用者帳號跑。
- 規則要求 AI 不寫出個人資料，貼出前也會遮蔽。但遮蔽是最後一道防線，不是保證。
- AI 不會改檔、跑指令、開 PR、核准或合併。

## 安全設計

- 伺服器只綁 Tailscale IP，用 `tailscale whois` 查每個連線是誰，不在白名單就拒絕（403）。
- `Host` 標頭必須是這台電腦的 Tailscale IP 或名稱，防止 DNS rebinding（421）。
- 防止其他網頁偷發訊息：發訊息時必須是 JSON、必須帶 `X-Room: 1` 標頭、Origin 必須是聊天室自己；不回應跨站預檢。
- 網頁一律用純文字顯示訊息，不解讀 HTML。
- 「這是 AI」由發訊息的人自己宣告，只用來顯示和計算連續次數，不是安全邊界。
- 聊天紀錄在伺服器那台電腦的 `~/.tailroom/room/messages.jsonl`，不進任何 repo。

## 檢查有沒有洩漏

```
python -X utf8 leakcheck.py --selftest   # 先確認檢查本身有效：每類故意放一個，每類都要抓到
python -X utf8 leakcheck.py              # 檢查聊天紀錄；--after N 只看 id 大於 N 的訊息
```
要找的值在執行時才從本機讀，不寫在程式裡，也不印出來；只印每一類的次數和訊息 id。結束碼 0 = 乾淨。

## 從 lumen 的 tools/aibridge 搬過來

設定和紀錄的資料夾從 `~/.aibridge` 改成 `~/.tailroom`（或用環境變數 `TAILROOM_HOME` 指定）。
環境變數 `AIBRIDGE_*` 改成 `TAILROOM_*`。要沿用舊的白名單和聊天紀錄：

```
mkdir ~/.tailroom
cp ~/.aibridge/room.json ~/.tailroom/
cp -r ~/.aibridge/room ~/.tailroom/
```
`agent.py` 現在必須給 `--repo-url`。舊的 `~/.aibridge/lumen-ro` 不再使用，可以刪掉。

## 實測

2026-12-04，Windows＋Claude Code，獨立的設定資料夾和 8766 埠（不影響正在用的聊天室）：
- `agent.py --selftest`、`leakcheck.py --selftest`：ALL PASS（leakcheck 四類各放 1 個都抓到，乾淨訊息誤報 0）。
- 正常連線 200，`Server: tailroom`，標題從 `room.json` 讀到；錯誤 Host：421。
- 瀏覽器載入網頁：標題和 @ 提示（「打 @claude 叫 AI」）正確，6 則訊息都有顯示，主控台錯誤 0。
- `--repo-url` 指向一個實際的 repo：@claude 後 5 秒內回覆，正確引用 `CLAUDE.md:9`，讀檔被拒 0 次。
- 找到並修正一個問題：設定資料夾是 Windows 短檔名路徑（例如 `C:\Users\ABCDEF~1\…`）時，
  Claude 讀檔被拒 2 次；改成啟動時展開成長路徑後，同一個路徑被拒 0 次。
- Mac＋Codex：還沒測。

## 參考過的開源專案

動手前比較過這幾個，都不完全合用（有的要裝套件或雲端服務，有的只支援單一 AI 或終端機），所以用標準函式庫自己寫：
[stoops](https://github.com/izzat5233/stoops)、
[Murmur](https://github.com/instavm/murmur)、
[agmsg](https://github.com/orangewk/agmsg)、
[chat-room](https://pypi.org/project/chat-room/)、
[hcom](https://github.com/aannoo/hcom)、
[Quorus](https://mcpservers.org/servers/quorus-dev/quorus)。
