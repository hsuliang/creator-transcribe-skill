# Creator Transcribe Skill 維護規範

1. **每次更新必須同步文件與 Changelog**：
   只要修改或新增 `skills/creator-transcribe/` 內的任何功能、參數、流程或設定結構，在 `git push` 之前**必須一併檢查並更新根目錄的 `README.md`（功能說明、設定範例、Changelog）與 `用法備忘.md`**，確保文件與程式碼 100% 同步。
2. **嚴格禁止提交個資與金鑰**：
   推送前確認不含任何個人絕對路徑、個人品牌寫死字樣、`.env`、`config.json` 或 `.blogger_auth.json`。
