# 給 Claude 的指令範本

在另一個專案的 Claude 雲端 session 裡，把下面這段貼上，並把尖括號的部分換掉。

```text
請用 kaggle-gpu-runner（kgrun，https://github.com/timo893131/kaggle-gpu-runner）在 Kaggle 免費 GPU 上跑這個專案的 GPU 工作。

環境已經設定好，不要再跟我要 token：
- 網路代理會把 Kaggle API token 注入到 api.kaggle.com 和 www.kaggle.com 的請求 header；
- 下載輸出用的 www.kaggleusercontent.com 已經在白名單。

步驟：
1. 在 scratchpad 建 venv，安裝 kgrun（pip install "git+https://github.com/timo893131/kaggle-gpu-runner.git"）。
   之後每個指令前都要設定 export KGRUN_TOKEN_VIA_PROXY=1 KAGGLE_USERNAME=<Kaggle 帳號>。
2. 先讀這個專案的程式，設計階段：
   - 每個階段 ≤ 650 分鐘；
   - 程式要能續跑：每完成一個 job 就寫完成標記到 $KGRUN_STATE，並用 $KGRUN_BUDGET_LEFT 判斷還來不來得及開始下一個 job；
   - 資料在 setup 裡下載，不要上傳。
   寫出 kgrun.toml，用 kgrun check 檢查，再用 kgrun render 看產生的程式。
3. 先在本機用小資料或合成資料跑通，commit 並 push 到 GitHub（Kaggle 會 clone 那個 commit），再 kgrun push <stage>。
4. 用 Monitor 執行 kgrun watch <stage...> --requeue-after 30 --interval 90 監看。
   排隊太久，kgrun 會自動刪掉重送；同時最多 2 個 GPU 階段。
5. 跑完後用 kgrun output <stage> -o <scratchpad 資料夾> --exclude <資料快取> "*.pt" 下載，再檢查有沒有失敗的指令（$KGRUN_STATE/kgrun_stage_*.json）。
6. 先用 kgrun quota 確認本週 GPU 額度夠用。

規則：
- 數字只能來自實際跑出的結果檔，並標註來源；
- 不要提交資料集、token、權重；
- 每個階段一個分支一個 PR，不要合併；
- 完成後用繁體中文回報：做了什麼、測試結果、用了多少 GPU 時數。
```

## 如果新專案用的是另一個雲端環境

要先在環境設定加上：
- **網路密鑰**：Kaggle API token 綁定 `api.kaggle.com` 和 `www.kaggle.com`。session 會用表單跟你要，不要把 token 貼在對話裡；
- **網路白名單**：`www.kaggleusercontent.com`。
