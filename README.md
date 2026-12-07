# kaggle-gpu-runner（`kgrun`）

用指令列（或 Claude 的雲端 session）在 **Kaggle 免費 GPU** 上跑分段、可續跑的 GPU 工作。

每個階段（stage）會變成一個私人 Kaggle script notebook：
- clone 你 repo 的固定 commit，執行你指定的指令；
- 後面的階段自動讀前面階段的輸出，用來接續狀態和 checkpoint；
- 跑完後下載結果。

`kgrun` 是從 [Open-Vocabulary-Detection](https://github.com/timo893131/Open-Vocabulary-Detection) 的 Phase 2 抽出來的：那次在 Kaggle T4 上跑了 4 個階段、41 個 job。

## 安裝

```bash
pip install "git+https://github.com/timo893131/kaggle-gpu-runner.git"
# 或在 clone 下來的資料夾裡：pip install -e ".[dev]"
```

需要 Python 3.11+，以及 Kaggle API token，三種方式擇一：
- `KAGGLE_API_TOKEN` 環境變數；
- `~/.kaggle/access_token`；
- 由網路代理把 token 注入 header（見下方〈在 Claude 雲端 session 裡用〉）。

Kaggle 帳號要先完成手機驗證，才能用 GPU 和網路。

## 快速開始

```bash
cd your-project
kgrun init                 # 產生 kgrun.toml 範本，改成你的設定
kgrun check                # 檢查設定，列出各階段與輸入
git push                   # Kaggle 會 clone 你的 repo，所以 commit 要先推上去
kgrun push train           # 送出 train 階段（私人 GPU notebook）並開始執行
kgrun watch train --requeue-after 30   # 監看狀態與紀錄；排隊超過 30 分鐘自動重送
kgrun output train -o out/train --exclude data_cache "*.pt"
kgrun push eval            # 讀 train 的輸出
```

## kgrun.toml

```toml
[project]
user = "your-kaggle-user"          # 或設定 KAGGLE_USERNAME
repo = "https://github.com/OWNER/REPO.git"   # Kaggle 要能 clone（公開 repo）
slug_prefix = "myproj"             # notebook 名稱為 <slug_prefix>-<stage>
state_dir = "state"                # $KGRUN_STATE：在階段之間傳遞，並保留為輸出
gpu = "NvidiaTeslaT4"              # "Gpu" = Kaggle 預設 GPU；"" = 只用 CPU
internet = true
budget_min = 650                   # 每階段分鐘數；Kaggle 單次最長 12 小時
setup = ["pip install -q -r requirements.txt"]
env = { MY_FLAG = "1" }            # 額外的環境變數（不要放密鑰）
fail_on_error = false              # true：有指令失敗時，notebook 狀態變成 ERROR

[stages.train]
run = ["python train.py --out $KGRUN_STATE --budget-min $KGRUN_BUDGET_LEFT"]

[stages.eval]
inputs = ["train"]                 # 讀 train 的輸出（會遞移：也會帶上 train 的輸入）
run = ["python eval.py --ckpt $KGRUN_STATE"]
gpu = ""                           # 這個階段只用 CPU
```

完整範例見 [examples/open-vocabulary-detection.toml](examples/open-vocabulary-detection.toml)，內容是 4 個階段、B 和 C 可以同時跑。

### 每個階段在 Kaggle 上做什麼

1. 在 `/tmp/kgrun_code` clone `repo`，checkout 送出時的 commit。
2. 把輸入階段的 `state_dir` 依相依順序複製到 `/kaggle/working/<state_dir>`；後面階段的同名檔案會覆蓋前面的。
3. 依序執行 `setup` 和 `run` 的指令（`bash -c`，工作目錄是 repo），可用的環境變數：

| 變數 | 內容 |
|---|---|
| `KGRUN_STAGE` | 階段名稱 |
| `KGRUN_STATE` | 持續傳遞的資料夾，寫在這裡的東西下一個階段讀得到 |
| `KGRUN_CODE` | clone 下來的 repo |
| `KGRUN_WORKING` | 輸出資料夾（`/kaggle/working`），寫在這裡的東西都會成為輸出 |
| `KGRUN_INPUTS` | 輸入資料夾，以 `:` 分隔 |
| `KGRUN_BUDGET_LEFT` | 這個階段剩下的分鐘數，每個指令執行前重算 |

4. 在 `$KGRUN_STATE/kgrun_stage_<stage>.json` 記錄每個指令的 exit code 與耗時。

**讓工作可以續跑**：程式每完成一個 job 就寫一個完成標記，下次跳過；並用 `$KGRUN_BUDGET_LEFT` 判斷是否還來得及開始下一個 job。這樣斷掉或超時之後，重送同一個階段就會接著跑。

## 指令

| 指令 | 作用 |
|---|---|
| `kgrun init` | 產生 `kgrun.toml` 範本 |
| `kgrun check` | 驗證設定（未知輸入、循環、GPU 名稱、預算），列出階段圖 |
| `kgrun render STAGE -o DIR` | 只產生 notebook 資料夾，不送出 |
| `kgrun push STAGE [--commit SHA]` | 送出並開始執行；預設送 HEAD，commit 不在遠端時會拒絕 |
| `kgrun status [STAGE ...]` | 各階段狀態 |
| `kgrun logs STAGE [--grep RE]` | 執行紀錄（純文字） |
| `kgrun watch STAGE ... [--requeue-after MIN] [--interval S]` | 印出狀態變化和新的紀錄行，所有階段結束才停；全部 COMPLETE 時 exit 0 |
| `kgrun output STAGE -o DIR [--exclude GLOB ...]` | 下載輸出，並刪掉不要的路徑（例如資料快取、權重） |
| `kgrun quota` | 本週 GPU 使用量和剩餘時數 |
| `kgrun delete STAGE` | 刪除 notebook；排隊中的執行也會一起取消 |

## 已知狀況

- **一直排隊（QUEUED）**：Kaggle 的 batch GPU 執行有時會排好幾個小時；刪掉後重送，通常會立刻開始。`kgrun watch --requeue-after 30` 會自動做這件事，用的是上次送出的同一個 commit。
- **同時最多 2 個 GPU batch session**：超過時 push 會被拒絕（`Maximum batch GPU session count of 2 reached`）。
- **單次最長 12 小時**：`budget_min` 上限是 715，建議 650，留時間給安裝與打包。
- **每週約 30 小時 GPU**：用 `kgrun quota` 查。
- **私人 repo**：Kaggle 無法 clone。不要把 token 放進 repo URL，那會出現在 notebook 程式碼裡。
- **資料集**：在 notebook 裡下載就好，不要上傳成公開 Kaggle dataset。下載輸出時用 `--exclude` 把資料快取刪掉，也不要提交進 repo。

## 在 Claude 雲端 session 裡用

在 Claude 的雲端 session 裡，Kaggle token 是由網路代理注入到請求 header 的。新版 Kaggle CLI 會先把 token 放在請求內容裡自我檢查，這一步看不到代理注入的 token，所以每個指令都會回「Authentication required」。設定這兩個變數之後，`kgrun` 會略過那一步自我檢查，實際的 API 呼叫仍然帶著代理注入的 token：

```bash
export KGRUN_TOKEN_VIA_PROXY=1 KAGGLE_USERNAME=<你的 Kaggle 帳號>
```

環境需要：
- **網路密鑰**：Kaggle token 綁定 `api.kaggle.com` 和 `www.kaggle.com`；
- **網路白名單**：`www.kaggleusercontent.com`，下載輸出用。

可以直接貼給 Claude 的指令範本見 [docs/claude-prompt.md](docs/claude-prompt.md)。

## 開發

```bash
pip install -e ".[dev]"
python -m pytest -q      # 不需要網路或 Kaggle 帳號；runner 會在本機用暫存資料夾模擬 Kaggle 的目錄實際跑一次
```
