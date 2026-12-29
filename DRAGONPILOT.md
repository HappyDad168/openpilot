# dragonpilot 功能 × openpilot 1.0.1（comma 3）

基底：nyaasen/openpilot `c3-backport`（c11a69fb3，openpilot 1.0.1）。非官方版本，**只在電腦上測過，還沒有在 C3 或車上跑過**。

## 1. 放到你的 GitHub

先在 GitHub 建一個空的儲存庫（例如 `openpilot`），再於電腦執行：

```sh
export GIT_LFS_SKIP_SMUDGE=1
git clone --single-branch -b c3-backport https://github.com/nyaasen/openpilot.git dp
cd dp
git fetch ../dragonpilot-1.0.1-c3.bundle dp-1.0.1-c3:dp-1.0.1-c3
git push --no-verify https://github.com/你的帳號/openpilot.git dp-1.0.1-c3
```

`--no-verify` 會略過上傳模型的步驟。模型由裝置第一次開機時自動下載。

## 2. 裝到 C3

先備份：記下目前使用的 DP 網址，要保留的錄影先抓出來。

- **目前是 AGNOS 12.8（DP 0.11.1 使用的系統）**：在 C3 解除安裝現有軟體後，於 Custom Software 輸入
  `https://installer.comma.ai/你的帳號/dp-1.0.1-c3`。裝置會先把系統升級到 AGNOS 20.8（只寫入 boot 和 system），重開機後下載模型並編譯，第一次會花較久。
- **已經是 AGNOS 20.8**：上面的安裝網址不能用，改用 SSH：

```sh
cd /data && mv openpilot openpilot.old
git clone --recurse-submodules -b dp-1.0.1-c3 https://github.com/你的帳號/openpilot.git
sudo reboot
```

**絕對不要**把 C3X 或 comma four 的 bootloader（xbl、xbl_config、abl、aop、devcfg）刷進 C3。

## 3. 第一次開機會更新 panda 韌體

這版會把 C3 內建 panda 換成新韌體，alpha longitudinal 和 ALKA 都需要它。過程中不要斷電。
換過之後就不能直接切回 nyaasen 的 `c3-backport`，因為它看不懂也不會重刷新韌體。DP 和 sunnypilot 這類會自行刷 panda 的版本，會刷回它們自己的韌體。

## 4. 測試順序

1. **熄火（ACC ON、引擎不發動）**：確認沒有錯誤、三顆鏡頭都有畫面、車輛顯示正常。
2. **封閉場地、所有選項維持關閉**：先測一般車道維持與原廠 ACC。
3. **再開 ALKA**：測主開關能立即關閉、踩煞車時會繼續轉向、雙手能輕易蓋過方向盤。
4. **最後開 alpha longitudinal**（設定 → 開發人員）：先在低速、沒有其他車的地方測加速、煞停。

任何一步不正常就停下來，把錄影與錯誤訊息留著。

## 5. 使用前要知道

- **ALKA**：ACC 主開關一開就會開始轉向，不用按 SET；踩煞車不會停止轉向。要停用請關主開關。
- **alpha longitudinal**：由 openpilot 控制油門煞車，原廠的自動緊急煞車可能因此失效。
- **提示音「關閉」**：連「立即接管」警告都不會響。
- **Dashy**：沒有密碼，同一個網路的人都能看到錄影並改設定。請只在自己的熱點使用。
- **外接雷達**：走 CAN bus 1，而 J533 線束的 bus 1 上本來就有車輛訊號，兩者能否共用沒有驗證過。

## 6. 授權

`openpilot/dragonpilot/` 內的 dragonpilot 衍生程式**僅限非商業用途**（見該目錄 `LICENSE.md`）。
This project uses software from Haibin Wen and SUNNYPILOT LLC and is licensed under a custom license requiring permission for use.（見 `LICENSE.sunnypilot.md`）
