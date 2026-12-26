# Week 5：執行紀錄與邊界

## 執行方式

    set -a; source .env; set +a
    python3 week5_agent.py "任務描述"
    python3 week5_agent.py --dry-run "任務描述"

## 設定（環境變數）

| 變數 | 預設 | 說明 |
|---|---|---|
| NVIDIA_API_KEY | 無，必填 | 只從環境讀取，不寫入程式、不寫入 trace |
| MODEL | minimaxai/minimax-m3.1-flash | 模型名稱 |
| MAX_STEPS | 6 | 迴圈步數上限 |
| HTTP_TIMEOUT | 10 | http_get 逾時秒數 |
| MODEL_TIMEOUT | 60 | 呼叫模型逾時秒數 |
| WORKDIR | . | read_file 可讀取的根目錄 |
| TRACE_PATH | trace.jsonl | trace 檔路徑（append） |
| ALLOWED_HOSTS | example.com,example.org,127.0.0.1,localhost | http_get 主機白名單 |

## 護欄（最小權限）

| 工具 | 規則 | 被拒絕時 |
|---|---|---|
| read_file | 路徑解析後必須在 WORKDIR 內；拒絕 ../、絕對路徑、symlink 逃逸；拒絕 .git 與 .env* | permission_denied + reason |
| http_get | 只允許 http/https；主機必須在 ALLOWED_HOSTS；不跟隨轉址 | permission_denied + reason |
| 全部 | 先過護欄再執行；dry-run 也會過護欄 | 同上 |

## --dry-run

模型仍會被呼叫（需要它提出工具呼叫），但工具不會真的執行。trace 記錄 dry_run_skip 與預計動作。

## trace.jsonl 事件

每行一個 JSON：ts、run_id、step、type，加上各事件的欄位。

| type | 內容 |
|---|---|
| run_start | 任務、模型、max_steps、timeout、白名單、dry_run |
| model_request | 模型、messages 筆數、工具名稱 |
| model_response | status、finish_reason、usage、tool_calls 名稱、內容前 120 字 |
| tool_call | 工具名稱、模型建議的 arguments（前 200 字） |
| guard_denied | 被拒絕的工具與原因 |
| dry_run_skip | dry-run 下預計的動作 |
| tool_result | ok、error_type、結果摘要（前 200 字） |
| model_error | API 錯誤的 status 與摘要 |
| run_end | stop_reason（final_answer / max_steps / run_error）、messages 筆數 |

不記錄：Authorization header、完整 Request/Response body、完整本機路徑。

## 已知限制

- 白名單比對的是主機名稱，不檢查解析後的 IP。
- 預設白名單含 127.0.0.1 與 localhost，僅為本機測試方便，正式使用應移除。
- read_file 的檢查與開檔是兩個步驟，並非原子操作。
- 沒有提供指令執行工具，因此沒有指令白名單。
- trace.jsonl 使用 nvidia/nemotron-3.5-lightning-30b-a3b 產生:課堂指定的 minimaxai/minimax-m3.1-flash 在測試期間無回應(first_byte=0,逾時 30 秒以上)。
