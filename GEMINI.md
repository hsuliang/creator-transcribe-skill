# Creator Transcribe Skill 維護規範

1. **每次更新必須同步文件與 Changelog**：
   只要修改或新增 `skills/creator-transcribe/` 內的任何功能、參數、流程或設定結構，在 `git push` 之前**必須一併檢查並更新根目錄的 `README.md`（功能說明、設定範例、Changelog）與 `用法備忘.md`**，確保文件與程式碼 100% 同步。
2. **嚴格禁止提交個資與金鑰**：
   推送前確認不含任何個人絕對路徑、個人品牌寫死字樣、`.env`、`config.json` 或 `.blogger_auth.json`。
3. **跨平台 CI（GitHub Actions）寫作鐵律（防止 Windows PowerShell 爆雷）**：
   - Windows runner 預設使用 PowerShell，不認 `\"` 跳脫且不相容 POSIX 語法。
   - **禁止**在未指定 `shell: bash` 的 workflow step 中使用 inline `python -c`、`\"` 跳脫、`/dev/null`、heredoc（`<<EOF`）或 `&&`／`||`。
   - 任何多步驟或含引號／中文／HTML 的測試邏輯，一律抽成獨立 `.py` 腳本（放在 `skills/creator-transcribe/scripts/`，如 `ci_smoke.py`）再由 workflow 單行呼叫，或明確加上 `shell: bash`。
   - 修改 `.github/workflows/*.yml` 後，推送前**必須在本機執行 `python3 skills/creator-transcribe/scripts/check_workflows.py`** 確認通過。
