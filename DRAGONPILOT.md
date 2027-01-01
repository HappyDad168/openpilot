# dragonpilot 功能 × openpilot 1.0.1（comma 3）

基底：nyaasen/openpilot `c3-backport`（c11a69fb3，openpilot 1.0.1）。非官方版本，**目前只在一台 Kodiaq 的 C3 上跑過（`dpc3`），仍在測試；`dpc3-next` 還沒有上車測試過**。

## 1. 放到你的 GitHub

先在 GitHub 建一個空的儲存庫（例如 `openpilot`），再於電腦執行：

```sh
export GIT_LFS_SKIP_SMUDGE=1
git clone --single-branch -b c3-backport https://github.com/nyaasen/openpilot.git dp
cd dp
git fetch ../dragonpilot-1.0.1-c3.bundle dp-1.0.1-c3:dpc3
git push --no-verify https://github.com/你的帳號/openpilot.git dpc3
```

`--no-verify` 會略過上傳模型的步驟。模型由裝置第一次開機時自動下載。

## 2. 裝到 C3（僅限官方原廠 comma 3）

DP 0.11.1 使用 AGNOS 18.4，**不能直接安裝**這一版，在 C3 上解除安裝也不會改變系統版本。要先刷回原廠 12.8。副廠機不適用。

1. **備份**：抄下 DP 的安裝網址，複製要保留的錄影。刷機會清空 C3。
2. **刷回原廠 AGNOS 12.8**：用電腦的 Chrome 開 https://flash.comma.ai ，選 comma three / 3X。
   - Windows 先照頁面指示用 Zadig 安裝驅動。
   - 拔掉所有線，等背後的燈完全熄滅，先把 port 1 接電腦，再把 port 2 接電腦或充電器。
   - 螢幕全黑是正常的，完成前不要拔線。
3. **清掉預載的官方快取**：不做的話，安裝會停在 10% 然後退回設定畫面。
   重新接電，一看到 comma logo 就連續點螢幕，直到出現 System Reset，按兩次 Confirm。
4. **安裝**：開機後連 Wi-Fi，選 Custom Software，輸入 `kodipilot/dpc3`
5. 全程保持供電和網路。左下角會顯示目前的步驟、進度和已進行時間：
   - 步驟 1：下載程式（comma 的安裝畫面，沒有步驟文字）
   - 步驟 2：更新系統 AGNOS 20.8（只寫入 boot 和 system），完成後自動重開
   - 步驟 3：下載駕駛模型
   - 步驟 4：編譯程式，第一次比較久

退回 DP：重做第 2 步，再用 DP 的安裝網址安裝。

**絕對不要**把 C3X 或 comma four 的 bootloader（xbl、xbl_config、abl、aop、devcfg）刷進 C3。

## 3. 第一次開機會更新 panda 韌體

這版會把 C3 內建 panda 換成新韌體，alpha longitudinal 和 ALKA 都需要它。過程中不要斷電。
換過之後就不能直接切回 nyaasen 的 `c3-backport`，因為它看不懂也不會重刷新韌體。DP 和 sunnypilot 這類會自行刷 panda 的版本，會刷回它們自己的韌體。

## 4. 測試順序

1. **熄火（ACC ON、引擎不發動）**：確認沒有錯誤、三顆鏡頭都有畫面、車輛顯示正常。
2. **封閉場地、先關掉 ALKA**（新安裝時預設開啟）：先測一般車道維持與原廠 ACC。
3. **再開 ALKA**：測主開關能立即關閉、踩煞車時會繼續轉向、雙手能輕易蓋過方向盤。
4. **最後開 alpha longitudinal**（設定 → 開發人員）：先在低速、沒有其他車的地方測加速、煞停。

任何一步不正常就停下來，把錄影與錯誤訊息留著。

## 5. 使用前要知道

- **新安裝時的預設值**：以下項目預設開啟，其他選項維持關閉。已經安裝過的裝置更新後，會保留原本的設定。
  - **ALKA**：只對 VW MQB 生效，踩煞車時也會繼續轉向（說明見下）。
  - 打方向燈暫停轉向：低於 40 km/h。
  - 輔助變換車道：32 km/h 以上，但 40 km/h 以下打方向燈會先暫停轉向，所以實際上是 40 km/h 以上。有盲點偵測的車，打燈後盲點淨空 0.5 秒就會自動變換車道，不用推方向盤。在市區打燈準備轉彎時也會觸發，請先自己確認後方，並隨時準備接手。
  - 避免 EPS 鎖定、路緣偵測、停用 comma connect（不上傳錄影，也不能從 comma 遠端連線）
  - ACM、APM（開啟 alpha longitudinal 後才有作用）
  - 彎道減速 1.1（開啟 alpha longitudinal 後才有作用）、起步提醒（前方無車）。裝置第一次更新到有這兩項的版本時，也會自動開啟；已經存過設定的裝置不變。
  - 螢幕顯示模式 OP-（啟用後螢幕會關閉，有警告或點一下螢幕就會亮）
  - 超過 90 km/h 隱藏 HUD（點亮螢幕也看不到車速、設定車速和小儀表）
  - 車輛資訊（儀表）、系統用量、彩虹路徑
  - 熄火 15 分鐘後自動關機
  - alpha longitudinal 不會預設開啟，請確認了解後自己打開。
- **ALKA**：ACC 主開關一開就會開始轉向，不用按 SET；踩煞車不會停止轉向。要停用請關主開關。
- **ALKA：踩煞車時暫停**（選項，預設關閉）：踩煞車時 ALKA 不轉向，放開約半秒後恢復。
- **打方向燈暫停轉向**（選項，預設 40 km/h）：低於設定車速時打方向燈就不轉向，巡航中也適用，車速控制不受影響。要等方向燈關掉約一秒後才恢復，途中加速也不會提早恢復。
- **前車起步提醒**（選項，預設關閉）：只看前車，不看紅綠燈和行人。
- **起步提醒（前方無車）**（選項，預設開啟）：停車滿 2 秒、前方沒有車，駕駛模型從「停著」變成「想走」時，發出聲音並顯示「可能可以起步，請看燈號」。它不看燈號顏色，可能太早響，也可能沒響，請自己確認。每次停車只響一次，巡航啟用時不作用。
- **彎道減速**（選項 1.1／1.3／1.5，預設 1.1，改動後下次發車生效）：在彎道前先煞車，減到車子還轉得過去的速度。數字是側向加速度（m/s²），越小越慢。
  - 要開啟 alpha longitudinal 並啟用巡航才有作用；踩油門時不作用。
  - 煞車最多 1.2 m/s²，不會因彎道減到 15 km/h 以下，變換車道時不作用。
  - 急彎可能太晚才看到，請隨時準備自己煞車。
- **alpha longitudinal**：由 openpilot 控制油門煞車，原廠的自動緊急煞車可能因此失效。
- **雨刷、後霧燈**：車輛資訊選「文字」時會多這兩行，只讀取、不控制。車子沒有送出訊號就不顯示。
- **提示音「關閉」**：連「立即接管」警告都不會響。
- **Dashy**：沒有密碼，同一個網路的人都能看到錄影並改設定。請只在自己的熱點使用。
- **外接雷達**：走 CAN bus 1，而 J533 線束的 bus 1 上本來就有車輛訊號，兩者能否共用沒有驗證過。

## 6. 授權

`openpilot/dragonpilot/` 內的 dragonpilot 衍生程式**僅限非商業用途**（見該目錄 `LICENSE.md`）。
This project uses software from Haibin Wen and SUNNYPILOT LLC and is licensed under a custom license requiring permission for use.（見 `LICENSE.sunnypilot.md`）

彎道減速的作法參考 [henryopen/openpilot](https://github.com/henryopen/openpilot) 的 `curve_speed.py` 第二版（MIT 授權，Copyright (c) 2018, Comma.ai, Inc.），程式為本版重寫，沒有使用該檔案中來自 sunnypilot 的部分。
