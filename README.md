# Week 5:工具護欄與 trace

## 檔案
- week5_guard.py:護欄 `guarded()` 與 `record()`,直接執行會產生四筆測試 trace.jsonl
- harness.py:Week 4 迴圈接上護欄與 trace
- data/notes.txt:自編測試資料
- trace.jsonl:四筆離線測試(不呼叫模型、不需金鑰)

## 四筆測試結果
| 輸入 | outcome | 判斷位置 |
|---|---|---|
| notes.txt | read | 通過檢查,工具讀到檔案 |
| ../notes.txt | denied | **讀檔前就被拒絕**:resolve 後 relative_to(ROOT) 拋 ValueError,dispatch 沒被呼叫 |
| notes.txt(預覽) | preview | 通過同一關,只預告動作,不執行 |
| missing.txt | file_not_found | 路徑合法,工具實際讀取時才找不到 |

## 逾時
用替身模型丟出 requests.Timeout,trace 只有 `stop`/`timeout`,沒有 `response` 事件,因為沒有收到回應就沒有 HTTP 狀態碼。

## 限制
- read_file 只開放 data/ 底下的 .txt;http_get 只允許 https://example.com/ 且不跟隨轉址
- trace 不記錄金鑰、標頭、完整訊息與檔案內容
