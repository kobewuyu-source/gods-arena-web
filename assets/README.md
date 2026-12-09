# assets/ 素材說明

遊戲啟動時會自動檢查 `assets/characters/<角色>/`：
- 有素材 → 使用 LPC 角色動畫 (待機、走路、揮砍、突刺、射擊、施法、受傷)
- 沒有素材 (或把 `Config.USE_SPRITES` 設為 False) → 自動改用程式繪製的 Q 版角色

角色已包含頭部、眼睛與眉毛圖層，所以每個角色都看得到臉 (戰士改用露臉的野蠻人鼻盔)。
目前共有 8 個角色資料夾：
- 男性：`knight` 騎士、`warrior` 戰士、`archer` 弓手、`mage` 法師、`rogue` 盜賊、`priest` 牧師、`monk` 武僧
- 女性：`sorceress` 魔女

遊戲開始時會先進「選角畫面」，由你挑選外觀，三位電腦玩家會從剩下的角色中隨機挑不同的外觀。
(`sorceress` 的長袍圖層缺少待機/突刺/射擊動作，遊戲會自動用走路的第一格代替。)

## 換成自己的角色圖
到 Universal LPC Spritesheet Character Generator 做好角色後，匯出「每個動作一張圖」，
把這 7 個檔案放進對應資料夾即可：

    idle.png  walk.png  slash.png  thrust.png  shoot.png  spellcast.png  hurt.png

格式：每格 64x64，列順序 = 上、左、下、右 (hurt.png 只有 1 列)。
想新增角色外觀：在 `CHAR_KINDS` 與 `CHAR_NAMES` 加名稱，並建立同名資料夾放入 7 張動畫圖。

## 授權
`characters/` 內的圖層取自 Universal LPC Spritesheet Character Generator
(https://github.com/LiberatedPixelCup/Universal-LPC-Spritesheet-Character-Generator)，
授權為 CC-BY-SA 3.0 / GPL 3.0 / OGA-BY 3.0 等。作者與來源詳見 `characters/CREDITS.txt`，
散布遊戲時請保留該檔案，並以相同授權散布這些圖檔。

## 地圖與特效素材 (Kenney, CC0)
- `tiles/`：草地 (grass_*)、泥土 (dirt_*，出生台底圖)、小花 (flower_*，隨機點綴在草地上)、
  障礙物 (tree_* pine_* bush_* rock_*，每局隨機挑)。
  樹木是 64x128 (1x2 格高)，其餘 64x64；像素風，與 LPC 角色風格一致。
  想加新外觀：放一張 PNG，檔名用 tree / pine / bush / rock 開頭即可 (例如 `rock_7.png`)。
- `particles/`：特效用的白色透明圖 (火焰、閃電、月牙斬、符文圈、星芒、煙霧…)，遊戲會依顏色自動上色。
- 這兩個資料夾不存在，或把 `Config.USE_SPRITES` 設為 False，就會改用程式繪製的地圖與特效。
- 授權：Kenney 素材為 CC0，見 `KENNEY_CREDITS.txt`。

## 技能 Cut-in 演出
已改為獨立工具：見 `../tools/README.md`。遊戲只播放 `grid_battle.py` 旁的 `swrodman_cutin.gif`。
