# 可追蹤的 CLI Agent(Week 1–6 整合)

接收任務、呼叫模型、執行受限工具、把結果(含失敗)回填給模型,並在紀錄中寫出停止原因。

## 啟動

Debian/Ubuntu 若建立虛擬環境失敗,先執行 `sudo apt install python3-venv`。

    python3 -m venv .venv && source .venv/bin/activate
    pip install -r requirements.txt
    read -rs -p "NVIDIA_API_KEY: " NVIDIA_API_KEY; echo; export NVIDIA_API_KEY
    python3 harness.py --dry-run "Read notes.txt once and report the planned action."
    python3 harness.py "Read missing.txt first. If it fails, fetch https://example.com/ and explain both results."

每次執行會覆寫 `demo.jsonl`。`--dry-run` 只預覽工具動作,模型仍會收到任務並可能計費。
離線測試(不需金鑰):`python3 week5_guard.py`、`python3 week6_repeat_test.py`。

## 檔案
| 檔案 | 用途 |
|---|---|
| harness.py | 命令列入口、模型呼叫、多輪迴圈、重複限制 |
| week4_multi_tools.py | 工具註冊表、成功/失敗統一信封、讀檔與抓網頁的實作 |
| week5_guard.py | 工具護欄 `guarded()` 與 `record()`,直接執行產生 trace.jsonl |
| week6_repeat_test.py | 重複限制的離線測試(替身模型) |
| data/notes.txt | 自編練習檔 |
| trace.jsonl | 第 5 週四筆離線測試 |
| preview.jsonl | `--dry-run` 的紀錄 |
| demo.jsonl | 完整任務的紀錄 |
| repeat_trace.jsonl | 重複限制測試的紀錄 |
| week6_compare.py | 修改前後比較腳本 |
| compare_before.jsonl、compare_after.jsonl | 修改前後的紀錄 |

## 六週功能對照
| 週 | 功能 | 在哪裡看 |
|---|---|---|
| 1 | 模型 API 呼叫 | harness.py `call_model`;demo.jsonl 的 `request` / `response`(含 status) |
| 2 | 工具分派 | `tool` 事件的工具名稱;實際執行 guarded → dispatch → read_file |
| 3 | 多輪對話 | 每個 `request` 的 `messages` 逐輪增加 |
| 4 | 多工具與錯誤回填 | read_file 失敗(file_not_found)後,下一輪改用 http_get |
| 5 | 紀錄與限制 | `tool` 事件的 ok / preview / error;trace.jsonl |
| 6 | 整合與延伸 | 單一指令入口;重複呼叫限制 |

## 工具與存取限制
- `read_file`:只讀 `data/` 底下的 `.txt`。路徑先 resolve 再檢查是否在 data/ 內,越界在讀檔前就被拒絕(denied)。
- `http_get`:只允許 `https://example.com/`(參數必須完全相同),逾時 10 秒,不跟隨轉址。
- 其他工具名稱一律 denied。預覽(`--dry-run`)先過同一關,兩個工具都不執行。
- 紀錄不寫入金鑰、請求標頭、完整訊息與檔案內容。

## 設定(環境變數)
| 變數 | 預設 | 說明 |
|---|---|---|
| NVIDIA_API_KEY | 必填 | 只從環境讀取 |
| MODEL | minimaxai/minimax-m3.1-flash | 模型名稱 |
| MAX_STEPS | 6 | 迴圈上限 |
| TIMEOUT | 60 | 模型請求逾時秒數 |
| MAX_REPEAT | 2 | 同一組工具與參數最多允許次數 |

MAX_STEPS、TIMEOUT、MAX_REPEAT 必須是正整數。

## 停止條件(`stop` 事件的 reason)
| reason | 意思 |
|---|---|
| final | 模型回應沒有 tool_calls |
| max_steps | 用完 MAX_STEPS 輪 |
| timeout | 模型請求逾時;沒收到回應,所以沒有 `response` 事件與 HTTP 狀態碼 |
| repeat_limit | 同一組工具與參數超過 MAX_REPEAT 次 |

## 我新增的設計:重複呼叫限制
- **問題**:模型可能反覆要求同一份檔案。MAX_STEPS 只限制整個任務的輪數,無法區分「重讀同一份」和「依序讀兩份」。
- **修改**:harness.py 的 `run` 為每個(工具名稱, 排序後的參數)計數,超過 MAX_REPEAT 就在執行前停止,記下 `stop` / `repeat_limit`。

## 示範任務使用的模型
測試期間 minimax 端點無回應,改用 nvidia/nemotron-3.5-lightning-30b-a3b。

## 已知限制
- 重複判斷比對的是參數字串:`notes.txt` 和 `./notes.txt` 會算成不同組。
- `read_file` 只回傳前 200 字(第 4 週的實作)。
- 模型 API 回傳非 2xx 時,程式印出錯誤後直接結束,不會寫入 `stop` 事件。
- `--dry-run` 仍會呼叫模型。
- 白名單只有一個網址,不是通用的 HTTP 工具。

## AI 協作說明

我使用 Claude 協助:解釋各週概念、產生護欄與 harness 修改的程式草稿、排查 git 與 API 逾時問題、整理 README 架構。我自己驗證的方式:執行 week5_guard.py 的四筆固定測試並對照預期結果;用替身模型測試 timeout 與重複限制;用真實模型跑示範任務並逐行對照 demo.jsonl;提交前用自己的金鑰字串搜尋整個工作目錄與 git 歷史。

## 修改前後比較（同一個任務）
任務：模型連續要求讀 `notes.txt`（用替身模型固定劇本，可離線重現）。

    python3 week6_compare.py before 999   # 修改前：實質上沒有限制
    python3 week6_compare.py after 2      # 修改後：MAX_REPEAT=2

| 紀錄 | 結果 |
|---|---|
| compare_before.jsonl | 同一份檔被讀 5 次，最後 `stop` / `final` |
| compare_after.jsonl | 讀 2 次後，第 3 步出現 `stop` / `repeat_limit`，第三次沒有執行 |

**差異證據**：`compare_after.jsonl` 的 `{"event": "stop", "reason": "repeat_limit"}` 那一筆。
