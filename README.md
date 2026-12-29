# M2016 Auto Reload (Standalone)

[English Quick Start](README_EN.md) 

M2016「建构」自动装填独立补丁，作者：**Tideworn**。**当前版本：V1.0.1。**

**HELLDIVERS™ 1**（Steam / Windows）的单功能独立补丁：只保留 M2016「建构」开火后松开即自动补弹的逻辑，**完全不依赖、不运行 HellBox**，不改写游戏原文件，生成一次 `<包名>.patch_N` 后直接开游戏生效。

> 原始自动装填逻辑来自 **HalfSugar（半糖）** 的 HelldiversOptimization，经 **HellBox（作者 07，MIT）** 收录与转接；本版剥离了 HellBox 和 HelldiversOptimization 的配置、UI与其余模块，仅提取 M2016 单发自动装填并改为独立自安装脚本。

---

## 核心功能

- **M2016 专属自动补弹：** 使用 M2016「建构」（`equipment/wep_bolt_action_01`）打出一发并**松开开火键**后，自动触发单发装填。
- **不乱碰其他武器：** 默认白名单只有 M2016；M25「雷鸣者」等支援武器、SG-8「制裁者」等其他单发装填武器均不会触发。
- **仅本机玩家生效：** 只包装本地自己的潜兵状态，不污染队友。
- **动作安全判定：** 按住开火不装填；冲刺、瞄准走位照常自动补弹；翻滚、近战、切枪、交互、投掷、开地图等会阻止或打断自动装填。
- **无 HellBox 运行时：** 不读写 `hop.txt`，不依赖 `HellBoxAlive`、`HellBoxFrame`、`readability` 或其他扩展模块。
- **执行一次自安装：** 脚本被游戏加载后自行包装 `CharacterStateMachine.update`，不需要后台进程或外部循环调用。

---

## 目录结构

```text
m2016_autoreload/
├─ m2016_autoreload.lua      # 自动装填核心 Lua 脚本（UTF-8 无 BOM）
├─ make_m2016_patch.py       # 独立补丁生成脚本（仅 Python 标准库）
├─ README.md / README.txt    # 本说明
├─ LICENSE                   # MIT 许可证
├─ install.bat               # 可选：双击运行补丁生成
├─ out_m2016/                # 运行后生成：编译中间文件与补丁预览
└─ luajit-2.0/
   └─ src/
      ├─ jit/
      ├─ lua51.dll
      └─ luajit.exe
```

- `luajit-2.0` 必须保留 `src/luajit.exe`、`src/lua51.dll` 与 `src/jit/`；有 `COPYRIGHT` 也一并保留。
- 不需要复制 HellBox 的 `hellbox/`、`mod/hop/`、`mod/src/`、`ai/`、`camera-src/`、`music/` 等目录。

---

## 安装 / 卸载

1. **先关闭游戏**，并确认没有正在运行的 `HellBox.exe`。
2. 如果之前用 HellBox 装过核心补丁，先关闭 HellBox 顶栏「核心」或移除旧核心补丁，避免两个 Mod 同时覆盖 `character_state_machine`。
3. 在 `m2016_autoreload` 文件夹打开 CMD / PowerShell，执行：

```bat
python make_m2016_patch.py
```

也可以直接双击 `install.bat`。脚本会自动定位 Steam 的 Helldivers 目录，读取 `contents/settings.ini` 的启动包，生成并写入：

```text
<游戏目录>\contents\<启动包哈希>.patch_N
```

原版启动包为：

```text
contents\9e13b2414b41b842.patch_N
```

4. 直接启动游戏即可，**以后不需要启动 HellBox**。

**卸载 / 恢复原版：** 关闭游戏 → 删除本脚本生成的 `contents\<启动包哈希>.patch_N`。本 Mod 不覆盖游戏原文件，删除补丁即回原版。

**不要制造编号空洞：** 如果同时装了其他 Mod，只删除本 Mod 生成的对应编号补丁；`patch_0`、`patch_1`……中间断号会导致游戏停止读取更高编号补丁。

---

## 使用方法

### 1. 先试运行（不写游戏目录）

```bat
python make_m2016_patch.py --dry-run
```

会输出定位到的启动包、补丁预览路径和目标槽位，不改动游戏文件。

### 2. 手动指定游戏目录

自动定位失败时：

```bat
python make_m2016_patch.py --game-dir "D:\SteamLibrary\steamapps\common\Helldivers"
```

### 3. 游戏内行为

- 装备 M2016「建构」。
- 打一发，**松开开火键** → 自动补一发。
- 按住开火键连续操作时不会自动装填。
- 翻滚、近战、切枪、交互等会打断或阻止自动装填；回到正常状态且松开开火后继续自动补弹。

### 4. 如果想同时给 SG-8「制裁者」启用

默认关闭。打开 `m2016_autoreload.lua` 顶部，把：

```lua
local ENABLE_SG8 = false
```

改成：

```lua
local ENABLE_SG8 = true
```

保存为 UTF-8 无 BOM，删除旧的 `patch_N`，重新运行 `python make_m2016_patch.py`。

---

## 工作原理

游戏不会执行散装 `.lua`。`make_m2016_patch.py` 做的是：

1. 读取当前游戏启动包（原版 `boot` 或其他 Mod 改写后的启动包）；
2. 从启动包取出原版 `lua/character_states/character_state_machine` 字节码；
3. 在末尾追加 `m2016_autoreload.lua`；
4. 调用自带 LuaJIT 2.0 编译成字节码；
5. 只把改动后的 `character_state_machine` 写成差量补丁 `<启动包哈希>.patch_N`；
6. 放入游戏 `contents` 目录。

进游戏后，追加脚本执行一次并包装 `CharacterStateMachine.update`，之后由游戏每帧正常调用。

---
## 更新记录

### V1.0.1

- 修复 LuaJIT 环境下启动时 `Fatal Error!` 的崩溃问题。
- 改用局部变量防止重复包装，并为 `ctx.state` / `character.input` 增加类型保护。

### V1.0.0

- 首个版本：从 HellBox / HalfSugar HelldiversOptimization 提取 M2016 自动装填逻辑。
- 剥离 HellBox 运行时依赖，提供独立补丁生成脚本。
- 默认仅对 M2016「建构」生效。
---

## 常见问题

### 1. 提示找不到 `luajit.exe`

确认路径为：

```text
m2016_autoreload\luajit-2.0\src\luajit.exe
```

并确认同目录有 `lua51.dll` 和 `jit\`。不要只复制 `luajit.exe` 单文件。

### 2. 提示找不到 Helldivers 目录

使用 `--game-dir` 显式指定游戏根目录。根目录下应能看到 `contents` 文件夹。

### 3. 生成后进游戏没效果

依次检查：

- 是否关闭游戏后再运行脚本；
- `contents` 里是否生成了对应 `.patch_N`；
- 是否同时启用了 HellBox 核心或别的修改 `character_state_machine` 的 Mod；
- 补丁编号是否连续，不能有 `patch_0` 缺失却存在 `patch_1`；
- 测试武器是否为 M2016「建构」（`equipment/wep_bolt_action_01`）。

### 4. 会不会影响 M25「雷鸣者」等支援武器？

不会。默认只对 `equipment/wep_bolt_action_01` 生效，M25「雷鸣者」不在白名单内。

### 5. 会不会影响队友？

不会。脚本只包装本机玩家自己的状态，不会替队友装填，也不改队友武器数据。

### 6. 以前装过 HellBox 怎么办？

先关闭游戏，打开 HellBox 关闭顶栏「核心」，确认 HellBox 的核心补丁已撤下，再运行本脚本。不要两个核心补丁同时盖同一个 `character_state_machine`。

### 7. 重新运行脚本会不会覆盖旧补丁？

脚本会选择下一个空编号，例如已有 `patch_0` 时会生成 `patch_1`。编号更大的补丁生效，但旧补丁仍会保留。若要干净重装，先删除本 Mod 之前生成的 `patch_N`，再重新运行脚本。

### 8. 换电脑怎么迁移？

把整个 `m2016_autoreload` 文件夹复制走即可。新电脑只需要：

- 正版 Helldivers 1；
- Python 3；
- 关闭游戏后运行一次 `python make_m2016_patch.py`。

不需要安装或运行 HellBox。

### 9. 文件编码有要求吗？

`m2016_autoreload.lua` 必须保存为 **UTF-8 无 BOM**；带 BOM 可能导致 LuaJIT 语法错误。脚本读取时也会自动处理 BOM，但建议编辑器统一设为 UTF-8。

<sub>调试提示：运行后在 `out_m2016/` 可看到 `m2016_combined.lua`、`m2016_combined.ljbc` 与生成的 `.patch_N` 预览。修改 Lua 后记得删除游戏 `contents` 里旧的对应补丁再重新生成，避免堆叠多个历史槽位。</sub>

---

## 鸣谢与授权

本独立 Mod 由 **Tideworn** 提取与整理，遵循 **MIT License**，详见 `LICENSE`。

- **原始自动装填逻辑与环境查询：** **HalfSugar（半糖）** 的 HelldiversOptimization（`constitution.lua` / `context.lua`，经授权收录于 HellBox）。
- **框架与打包参考：** **HellBox**，作者 **07**（MIT License）。
- **LuaJIT 字节码工具：** **Mike Pall**（MIT License）。
- **独立提取与修改：** **Tideworn**。

非官方粉丝 MOD，与 Arrowhead Game Studios 或 Sony Interactive Entertainment 无关。HELLDIVERS 是 Sony Interactive Entertainment 的商标。请勿用于破坏他人联机体验。
