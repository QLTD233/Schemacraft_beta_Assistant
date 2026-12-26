# 窗口捕获、录制与 ROI 标注

这一层解决自动脚本的“眼睛”：在不录整个桌面、不依赖 N 卡即时回放的前提下，
只抓游戏自己的窗口画面；同时提供一个 ROI 标注工具，把事件格、精英框、HUD 数字等
位置固化成模板与 JSON，供后续的感知层（P1）使用。

相关代码：

* `src/schemacraft_assistant/capture/windows.py` —— 窗口枚举与抓帧（Win32 / GDI）。
* `src/schemacraft_assistant/capture/frame.py` —— `Frame` 数据结构、裁剪、缩放、空白检测。
* `src/schemacraft_assistant/capture/recorder.py` —— 连续录制与“最近 N 秒”环形缓冲。
* `src/schemacraft_assistant/tools/roi.py` —— ROI 数据模型、导出模板、JSON 边车。
* `src/schemacraft_assistant/tools/roi_gui.py` —— tkinter 标注器。

## 为什么 N 卡即时回放录不到

Instant Replay 录制的是**显示输出**（desktop / display capture），并且桌面捕获默认关闭。
它只对“全屏独占”或位于录制显示器上的桌面内容稳定生效；窗口化的游戏窗口位于副屏时
（本机桌面是 5120×1600 的横向双屏，游戏窗口在左侧副屏 `x≈-2566`），
既不在“当前显示器”范围内，也不是桌面帧缓冲区里的一块可识别内容，于是录出来是黑屏或空内容。

本工具的做法相反：**向窗口要它自己的像素**。`PrintWindow(hwnd, dc, PW_CLIENTONLY | PW_RENDERFULLCONTENT)`
让窗口（这里是 Unity 的 `UnityWndClass`）把客户区画进我们提供的内存 DC，完全不经过桌面合成器。
因此：

| 能力 | PrintWindow（默认） | 桌面 BitBlt（回退） | WGC（未实现，见路线） |
| --- | --- | --- | --- |
| 副屏窗口 | ✅ | ✅ | ✅ |
| 被遮挡 / 无焦点 | ✅ | ❌（被遮挡即黑） | ✅ |
| 最小化 | 通常 ❌ | ❌ | 部分窗口 ✅ |
| 2560×1440 单帧耗时 | ≈25 ms（约 39 fps 上限） | ≈50 ms | 更高 |
| 需要游戏改设置 | 否 | 否 | 否 |

`--backend auto`（默认）先试 PrintWindow，若整帧近乎全黑则自动回退桌面 BitBlt 并记住选择；
也可以用 `--backend print|desktop` 强制。

## 2560×1440 与 DPI

游戏要求窗口化 2560×1440。注意 Windows 的缩放（本机 150%）会让**未声明 DPI 感知**的程序
看到 1706×960 的“逻辑分辨率”，实际客户区是 2560×1440。`capture/windows.py` 在任何抓屏前调用

```python
SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))   # PER_MONITOR_AWARE_V2
```

失败时依次退到 `shcore.SetProcessDpiAwareness(2)` 与 `SetProcessDPIAware()`。
之后 `GetClientRect` 返回的就是物理像素，模板坐标与游戏坐标一一对应。

`schemacraft shot` 会对尺寸做检查：不是 2560×1440 时打印提示；`--strict` 时直接返回码 2，
方便脚本在开始前拦截（例如游戏开成了全屏或 1920×1080）。

## 命令

```bash
# 1. 看窗口：标题、类名、进程、客户区大小、DPI
schemacraft windows

# 2. 只截游戏窗口，存 PNG（默认 PrintWindow，可遮挡、无焦点）
schemacraft shot --window LimbusCompany --out shots/plane1.png
schemacraft shot --window LimbusCompany --backend desktop --out shots/fallback.png

# 3. 只录游戏窗口
#    连续录制 60 秒 → MP4（需要 opencv-python，缺省时自动写 PNG 序列）
schemacraft record --window LimbusCompany --duration 60 --fps 20 --out clips/run.mp4
#    “即时回放”：内存里保留最近 20 秒，Ctrl+C 时落盘
schemacraft record --window LimbusCompany --last 20 --fps 20 --out clips/replay.mp4

# 4. ROI 标注（见下节）
schemacraft roi --window LimbusCompany --prefix node_event
schemacraft roi --image shots/plane1.png --prefix node_event
schemacraft roi --check          # 只检查 tkinter / Pillow 是否可用

# 5. 生成双击快捷方式（见下下节）
schemacraft launchers --dir .agent_work/tools
```

三个 GUI 也有独立入口（安装后可用）：`schemacraft-roi`、`schemacraft-template`、
`schemacraft-record`。

安装：

```bash
python -m pip install -e ".[capture]"   # ROI 工具需要 Pillow
python -m pip install -e ".[record]"    # 录 MP4 需要 opencv-python + numpy
```

纯截图不装任何依赖也能用：PNG 的编解码是仓库自带的（`capture/png.py`）。

录制说明：

* 帧率上限由 PrintWindow 决定（2560×1440 约 25 ms/帧）。`--fps 20` 足够看清投掷与移动；
  需要 60 fps 时要换 WGC 后端（见文末路线）。
* `--last N` 的内存约 `N × fps × 0.35 MB`，默认上限 512 MB；超限会提前报错而不是悄悄 OOM。
* 连续录制时如果目标以 `.mp4/.avi/...` 结尾但没有 opencv，会**自动改成 PNG 序列目录**并在
  stderr 说明，不会静默丢帧。

## 双击快捷方式（推荐）

```bash
schemacraft launchers --dir .agent_work/tools --python D:/Anaconda/python.exe
```

会在目标目录生成 `_python.cmd` + 8 个启动器 + `README.txt`，并建好
`shots/`、`templates/`、`recordings/` 三个子目录：

| 文件 | 作用 |
| --- | --- |
| `0-检查环境.cmd` | Python / tkinter / Pillow / OpenCV / 窗口列表自检 |
| `1-整图ROI标注.cmd` | 截游戏窗口 → 整图上点形状 → `shots/*.roi.json` + `templates/*.png` |
| `2-框选模板与蒙版.cmd` | 截游戏窗口或导入截图 → 正方/长方/多边形选区 → 自动或手绘蒙版 → 模板三件套 |
| `3-开始录制.cmd` | 自动找游戏窗口并开始录制，窗口里点“停止并保存” |
| `4-截图游戏窗口.cmd` | 单张截图到 `shots/shot_latest.png` |
| `5-窗口列表.cmd` | 命令行列出所有可见窗口 |
| `6-识别地图点状图.cmd` | 截一张当前画面，输出节点/连线的点状图（见 [PERCEPTION.md](PERCEPTION.md)） |
| `7-截图台.cmd` | 画面预览 + 选文件夹 + 按规则自动编号保存（见下文“截图台”） |

`_python.cmd` 按 `SCHEMACRAFT_PYTHON` → `D:\Anaconda\python.exe` →
`%LOCALAPPDATA%\Programs\Python313\python.exe` → `python` 的顺序探测。想换解释器时
改这个文件或设环境变量即可。启动器都会自己设置 `PYTHONPATH`，不要求先 `pip install`。

也可以在命令行复用同一套启动器（参数会透传）：

```bat
1-整图ROI标注.cmd --image shots\plane1.png --prefix node_event
3-开始录制.cmd --window LimbusCompany --fps 30
6-识别地图点状图.cmd --icons templates\icons --current-template templates\current.png
```

## 录制工具（GUI）

双击 `3-开始录制.cmd`（或 `schemacraft-record`）：

* 打开后自动选中 `LimbusCompany`，下拉框可换窗口；窗口信息里会显示客户区尺寸与
  DPI，不是 2560×1440 时会标黄提示。
* 设置：帧率 5–60、后端 `auto/print/desktop`、**连续录制**或**即时回放（最近 N 秒）**。
* 点“开始录制”后按钮变成“停止并保存”，画面区域每 250 ms 刷新一帧预览。
* 停止（或关闭窗口时确认）后自动写成
  `recordings/<窗口标题>_<YYYYmmdd_HHMMSS>.mp4`；缺 OpenCV 时写 PNG 序列目录。
* 录制在后台线程里跑，UI 不会卡；`--check` 只打印依赖与窗口列表。

## 框选模板 + 蒙版（GUI）

双击 `2-框选模板与蒙版.cmd`（或 `schemacraft-template`）。这是“先框一块，再决定要不
要抠背景”的工具，对应 LCWA 的 `roi_tool.py` 那一路：

1. **导入截图**：左上 `导入截图…`（或 `Ctrl+I`）可以打开任意 PNG/JPG，不要求游戏在跑；
   也可以在启动时 `--image shots/plane1.png`，或者干脆从游戏窗口现截（默认）。
2. **选输出文件夹**：`输出文件夹…` 会把保存位置改成任意目录（默认就是启动器所在的
   `templates/`），`打开文件夹` 直接跳到那里。
3. **选区**：三种模式——`正方形`（拖拽，短边为准）、`长方形`（自由拖拽）、`多边形`
   （逐点点选，双击/回车/空格闭合）。`c` 取消，`Backspace` 退掉多边形最后一个点。
   **多边形保存的是多边形本身**（alpha 只保留围住的区域，角落是透明的），不是它的
   外接矩形，也不再套用“收紧”；JSON 里的 `shape = {"kind": "polygon", "points": [...]}`，
   `mask_source = "polygon"` 可用来区分。
4. **收紧**：默认勾选“保存时收紧到图标”。保存时会在线稿上找图标的紧包围盒
   （先只看选区中心 45% 的区域，避开蓝色 splash 的边缘），再按 5% 余量裁一刀。
   **这一步很关键**：识别器会把模板归一化到图标外接框，框得越大、splash 边缘越容易
   混进“线稿”，图标就显得越小、匹配分数越低。建议把框拖成“图标外缘 + 一点余量”，
   不必贴着 splash 边缘。
5. **蒙版**：可以三种方式叠加。
   * *只保留白色线稿（推荐给节点）*：按亮度分位数保留图标白线，自动去掉 splash 和
     地图背景；适合战斗/事件/休息这类白色线稿图标；
   * *自动*：勾“自动抠背景”，在画面里点背景色作为种子（“拾取背景色”），调容差 0–80，
     或直接“自动四角”；
   * *手绘*：勾“手绘蒙版”后左键涂保留、右键擦除，笔刷 4–48 可选；“清空手绘/反相/全部
     保留”随时调整。手绘存在时优先于自动蒙版，右侧棋盘格预览即时显示结果。
6. `Ctrl+S` / “保存模板”写出三件套：`<name>.png`（RGBA 或 RGB）、`<name>.mask.png`
   （灰度 alpha）、`<name>.json`（`schema = schemacraft.template/1`，含 box、
   `mask_source`（auto/manual/stroke/none）、seeds、容差、文件列表）。

名称预设按“状态 + 类型”组织（见下一节）。`r` 重新截一张游戏画面（尺寸变了会先确认）。

小贴士：图标类模板**至少 48×48**（推荐 60–120 像素，约为图标本身的 1.2–1.5 倍）；
24×24 这种过小的图在归一化时会因为线稿像素太少而匹配不到。`current`（提灯）建议
截 96–160 像素，太小则多尺度模板定位会失败。

## 文件命名

* 录制：`recordings/<窗口标题>_<YYYYmmdd_HHMMSS>.mp4`，重名自动 `-2`、`-3`；
* 截图：`shots/shot_latest.png`（命令行）或 `shots/roi_<时间戳>.png` /
  `shots/template_<时间戳>.png`（GUI 重新截图）；
* 模板：`templates/<name>.png` + `.mask.png` + `.json`；推荐把全部模板放在同一个
  目录（默认 `<tools>/templates/`），用下面的命名约定区分状态与类型：

| 名称 | 含义 |
| --- | --- |
| `current` | 当前位置（提灯纹章），动态节点，拍一张即可 |
| `passed` | 已通过节点（黑色），用于判断“已完成” |
| `blue_battle` / `blue_elite` / `blue_boss` / `blue_rest` / `blue_event` / `blue_special` | **蓝色可达**状态的六种节点 |
| `gray_battle` / `gray_elite` / `gray_boss` / `gray_rest` / `gray_event` / `gray_special` | **灰色未到达**状态的六种节点 |

  `perception/icons.py` 会自动剥掉 `blue_`/`gray_` 前缀再解析类型，所以“蓝色战斗”和
  “灰色战斗”可以各存一套而不用改代码；`IconTemplates(dir, state="blue")` 还能只加载
  某一状态的模板。
* ROI 边车：贴在源图上，`shots/plane1.png` → `shots/plane1.png.roi.json`。

文件名里的非法字符（`<>:"/\|?*` 与控制字符）会替换成 `_`，中文会保留。

## HUD 数字识别（骰子 / 剩余投掷）

右下角两个数字是固定位置的，不需要 OCR：`perception/hud.py` 直接按 2560×1440 的
两个 ROI 取连通域，再和内置的 0–5 + `?` 数字模板做归一化相关（阈值 0.80）。

```bash
schemacraft hud                                # 截游戏窗口，读骰子点数与剩余投掷
schemacraft hud --image shots/shot.png --json  # 从截图读
schemacraft perceive --window L --hud         # 点状图标题里自动带上骰子/剩余
```

* 骰子未掷时读作 `?`（`roll=None`），掷出后是 1–3；
* 两处数字字体相同，同一套模板同时服务骰子与剩余投掷；
* 6–9 目前没有模板（图式构筑里用不到，但可以补）：把该数字用 `schemacraft-template`
  框出来（任何尺寸都行，读取时会自动缩放到 32×48），存成 `6.png`…放进一个目录，
  再 `schemacraft hud --templates 目录` 即可，不传 `--templates` 时用内置模板；
* 剩余投掷为 0 时游戏里可能是白色也可能是红色数字：内置有 `0.png`（红）与
  `0_white.png`（白）两版，文件名取第一个下划线前的部分当标签，同标签多模板取最高分；
* 如果游戏分辨率/UI 缩放变了，ROI 会按比例缩放，但 HUD 布局若有改动需要重新核对
  `DICE_ROI` / `THROWS_ROI`（`schemacraft hud --image` 快速验证）。

## 截图台（shotgui）

双击 `7-截图台.cmd`（或 `schemacraft-shotgui`）：

```bash
schemacraft-shotgui                       # 找游戏窗口，预览 + 按规则保存
schemacraft-shotgui --folder shots/地图    # 指定保存目录
schemacraft-shotgui --image shots/a.png   # 预览已有截图（此时只保存裁剪前的原图）
schemacraft-shotgui --check --folder x    # 只打印“下一张会存成什么”，不弹窗
```

界面里：

* **游戏窗口**：默认按标题 `LimbusCompany` + 类名 `UnityWndClass` 自动锁定；顶部下拉框列出
  当前所有可见窗口（标题｜客户区尺寸｜pid），点“刷新窗口”后再选一个点“锁定选中”。
  锁定信息会写进规则 JSON 的 `window` 字段，下次打开自动恢复。状态栏会显示实际后端：
  `print` 才是真正的窗口抓取，若是 `desktop` 会标明“桌面兜底，非窗口”——说明窗口没锁对。
  `--any-window` 可跳过标题/类名筛选，直接按客户区大小选最大的窗口。
* 中间是游戏画面预览（不点“刷新”时每 0.7 s 自动更新一次；`F5` 立即刷新）；
* 「文件夹」可手输、选择或新建子文件夹；「打开文件夹」直接跳资源管理器；
* 前缀 / 后缀 / 位数 / 起始编号决定文件名，例如 `shot_` + 3 位 → `shot_001.png`；
* 「下一张」实时显示按当前规则会存成什么名字；
* `Ctrl+S` 保存、`F12` 保存、`Esc` 关闭。

每条「文件夹 → 规则」记在**该文件夹里的 `naming_rules.json`**（换目录会自动加载对应
规则，也可以 `--rules` 指向别处）。保存前会扫描该目录下符合当前格式的文件，
取最大编号 +1，所以放到一半去别的目录、回来继续编号都不会撞号：

```json
{
  "schema": "schemacraft.shot-naming/1",
  "window": {"title": "LimbusCompany", "class_name": "UnityWndClass", "exe": "LimbusCompany.exe"},
  "folders": {
    "D:\\Example\\shots": {
      "prefix": "shot_", "suffix": "", "digits": 3, "start": 1
    }
  }
}
```

* 位数固定是文件名的一部分：`shot_007.png` 符合 3 位，`shot_7.png` 不会被算进编号；
* 换规则（改前缀/位数）后从新规则的 `start` / 已存在文件接着排，不会重命名旧图；
* 图片是原尺寸 PNG，不做缩放压缩。

## ROI 标注工具

目标是“在画面上点几个点围出形状”，把事件格、精英框、HUD 区域等固定下来，
并顺手导出模板 PNG。操作方式（与 LCWA 的 `roi_picker.py` 一致的习惯）：

| 操作 | 效果 |
| --- | --- |
| 左键 | 加一个顶点 |
| 双击 / 回车 / 空格 | 闭合当前形状 |
| 右键 | 有草稿时取消草稿，否则选中最上层的形状 |
| 中键拖动 / Shift+左键拖动 | 平移画面 |
| 滚轮 | 以光标为中心缩放 |
| Backspace | 删掉最后一个顶点 |
| Delete | 删除选中的形状 |
| Ctrl+Z | 撤销最后添加的形状 |
| `f` | 适配窗口 |
| `r` | 重新截图（仅 `--window` 模式） |
| `t` / `Ctrl+S` | 导出模板 / 保存 JSON |
| `Ctrl+D` | 复制选中的框（自动放到右侧/下方并保持同高） |

右侧面板可以改名称、类型（多边形/矩形）、备注。名称**完全自定义**：可以直接输入任意字符串
（中英文、数字、空格都行，空格和标点会转成 `_`，如 `默尔索 LCB 罪人` → `默尔索_LCB_罪人`），
也可以用下拉框选预设前缀自动编号。选中已有形状后改名字再按 **回车**（或点“重命名”），
会重命名形状、同步改名子框的 `parent`、并把 `templates/` 下对应的
`<name>.png` / `<name>.mask.png` / `<name>.json` 一并改名。

每建好一个形状会**自动**：

1. 追加到 `<image>.roi.json`（与 LCWA 相同的边车命名，`shot.png` → `shot.png.roi.json`）；
2. （默认关闭）按形状外接框裁剪出模板 `templates/<name>.png`。工具默认只记录 ROI 位置，
   不再自动生成模板；需要模板时勾上「建框即导出模板」，或用 **导出模板 / 导出全部**。

右侧还有三个开关：

- **吸附到选中框（12px）**：画矩形时，四条边离选中框不足 12px 会自动贴齐；
- **拖动时吸附对齐（12px）**：拖动已有框时，边/中线会吸附到其他框的边/中线；
- **新框自动嵌套到选中框**：新框落在选中框内部时，自动写成它的子级；
- **建框即导出模板**（默认关）：打开后每建一个框就顺带写 `templates/<name>.png`。

### 每张图一个工作目录

为了避免同名文件互相覆盖，工具默认把**每张图**放进以图片名命名的工作目录：

```
shots/
  20261211_214500/                 ← 截图时自动建（截图模式）
    20261211_214500.png
    20261211_214500.png.roi.json
    parent_boxes.json
    child_boxes.json
    templates/
  reward_latest4/                  ← 用 --image 打开时自动建
    shot_latest4.png.roi.json      ← 图仍在原处，只把边车和模板收进目录
    parent_boxes.json
    ...
```

- 用 `--image` 打开时，若 `--sidecar` 没给：边车写到 `<图片目录>/<图片名>/<图片名>.roi.json`；
  图片本身不动。
- 截图模式（不带 `--image`）直接存到 `shots/<时间戳>/<时间戳>.png`，边车、模板、索引都在同一目录。
- 「导入父框…」会自动扫描**当前目录与同级目录**的 `parent_boxes.json`（每图一个目录也能互相导入），
  导入时连子框一起复制、按目标图尺寸缩放，名字冲突自动递增。

**闭合多边形**：画完最后一个点后按 `Enter` / 双击 / 空格闭合；多于 4 个点的多边形不会被
吸附改成矩形（只对 4 点矩形做整框吸附，顶点吸附保留原多边形形状）。名称栏里按 `Enter`
也会闭合正在画的多边形。

**移动已有框**：左键点在框的**边线**上（不是框内空白）就能拖动整个框；框内空白仍用于
多边形加点。拖动父框时子框一起移动；松开后重新导出这些框的模板并保存 JSON。
`Esc` 取消拖动，光标移到边线上会变成移动样式。

“复制上一个”会复制当前选中框，右移 8px（右侧放不下时放下一行），
高度与尺寸完全一致——适合奖励页里一排卡面、一排小图标的重复框选。

JSON 结构（`schema = schemacraft.roi/1`）：

```json
{
  "schema": "schemacraft.roi/1",
  "image": "shots/plane1.png",
  "width": 2560,
  "height": 1440,
  "canonical_size": [2560, 1440],
  "source": {"window": "LimbusCompany", "class": "UnityWndClass", "dpi": 144},
  "regions": [
    {
      "name": "node_event_1",
      "kind": "polygon",
      "points": [[1802, 1240], [1874, 1240], [1874, 1322], [1802, 1322]],
      "note": "事件格图标",
      "template": "templates/node_event_1.png",
      "parent": ""
    }
  ]
}
```

### 父框与子框：两个索引文件

标注结果拆成两份，互不混合：

- `parent_boxes.json`（`schemacraft.parent-boxes/2`）——整图根框/父框，按 `(图片, 名称)` 存；
- `child_boxes.json`（`schemacraft.child-boxes/1`）——父框下的子框，**坐标相对父框左上角**，
  按 `(父框名, 名称)` 存，因此不同基础图片也能共用同一套父框/子框。

```json
// parent_boxes.json
{"schema": "schemacraft.parent-boxes/2",
 "boxes": [{"name": "card", "box": [824, 443, 285, 310], "image": "shot.png",
            "width": 2560, "height": 1440, "kind": "rect", "note": "", "created": "..."}]}

// child_boxes.json
{"schema": "schemacraft.child-boxes/1",
 "children": [{"parent": "card", "name": "persona", "box": [40, 30, 120, 40],
               "kind": "rect", "note": "persona", "created": "..."}]}
```

面板顶部「导入父框…」可以选另一个图片里存过的父框导入到当前图片：

- 勾选「连同子框一起导入」时一并复制它的子框；
- 目标图片尺寸不同则按比例缩放（2560×1440 → 1280×720 即 ×0.5）；
- 名字冲突会自动递增（`card_1`、`persona_2`），子框的 `parent` 同步改名。

坐标都是**图像坐标**（左上角 0,0，物理像素）。`RoiSet.load()` 也接受 LCWA 风格的
`{"shapes": [...]}`，方便把旧标注直接拿过来；`canonical_size` 缺省为 2560×1440。

常用名称预设（右侧下拉框）：`node_battle`、`node_elite`、`node_event`、`node_rest`、
`node_boss`、`node_current`、`node_empty`、`edge`、`hud_throws`、`hud_roll`、`hud_plane`、`plane`。
新形状默认从 `<prefix>_1` 开始自动编号。

### 嵌套模板与匹配（roimatch）

旧的一套“一个形状一个模板”的用法仍然兼容，但推荐用 **父框 + 子框**：

- 父框：整张卡面 / 整个节点（负责“在哪里”）；
- 子框：父框里用来区分类型的小区域（负责“是什么”），子框的 `parent` 写父框名。

匹配时先按父框做多尺度模板匹配，命中后在命中框内按比例换算子框位置，
用子框模板分类；子框分数低于 0.55 记 `unknown`：

```python
from schemacraft_assistant.perception.roimatch import RoiTemplates

templates = RoiTemplates.load("shots/reward.png.roi.json")
for hit in templates.match(bgr):
    print(hit.label, hit.score, hit.box)   # 例：persona 0.91 (824, 443, 285, 310)
```

**父框蒙版匹配（关键）**：奖励页的卡面大部分是插画，整卡灰度匹配对不上（同一张卡换个
角色就只有 0.4~0.6 分）。`RoiTemplates` 会自动把**子框区域挖空**，只留卡框和静态条带，
用 `TM_CCORR_NORMED + mask` 做“布局匹配”——同一排布的不同卡能稳定命中：

```bash
schemacraft roimatch --image shots/reward.png \
  --sidecar shots/reward.png.roi.json --threshold 0.55 --min-child-score 0.9
```

在用户提供的 `战斗奖励_卡包选择/shot_latest2.png` 上的实测（父框 `card_1`=人格、
`card_4`=E.G.O，尺度 1.0）：

| 目标 | 画面位置 | 分数 | 子框分 |
| --- | --- | --- | --- |
| card_1（人格） | (454, 422) | 0.796 | 1.000 |
| card_1（人格） | (788, 422) | 0.772 | 0.980 |
| card_1（人格） | (1121, 422) | 0.639 | 0.989 |
| card_4（E.G.O） | (1489, 422) | 0.807 | 1.000 |
| card_4（E.G.O） | (1823, 422) | 0.819 | 0.944 |

`--min-child-score 0.9` 会去掉背景里的低分误报；不加时在 0.55 阈值下还会多出 1 个
0.65 分的假命中，所以布局匹配建议把子框分过滤打开。

适配场景：奖励页“人格 / E.G.O”卡；父框=卡面，子框=左上角类型标记，
`label` 就是 `persona` 或 `ego`，脚本按标签取对应模板。

### 基础卡布局库与排布判定（layout）

奖励页的“一张卡”本身就是**带子框的父框**：父框=卡面，子框=卡里的固定位置（cost 角、
立绘、名字、图标行……）。同一排布里这些位置固定，所以可以把一张卡抽出来复用：

```
data/layouts/reward/
  persona_card/            # 人格卡
    layout.json            # name / label / source_image / 画布尺寸
    roi.json               # 父框 persona_card + 子框 persona_badge / persona_portrait / persona_name / persona_icons
    templates/*.png        # 父框与 4 个子框的模板
  ego_card/                # E.G.O 卡：ego_tier / ego_name / ego_icons / ego_art
  screens.json             # 已知排布：3p2e = {persona_card:3, ego_card:2}
```

从一张已标注的截图里导出（`--child 旧名=新名` 可重复）：

```bash
schemacraft layout export --sidecar "shots/.../shot_latest1.png.roi.json"   --parent card_1 --name persona_card --root data/layouts/reward   --child card_1_1=persona_badge --child card_1_2=persona_portrait   --child card_1_3=persona_name --child card_1_4=persona_icons
```

判定当前是哪一种排布：逐个布局匹配 → 统计命中数 → 与 `screens.json` 比对：

```bash
schemacraft layout detect --image "shots/.../shot_latest2.png"   --root data/layouts/reward --threshold 0.55 --min-child-score 0.8
# ego_card×2 + persona_card×3（对应排布 3p2e：3 人格 + 2 E.G.O）
```

实测：`shot_latest2.png`（3 人格 + 2 E.G.O）稳定得到 `persona_card×3 + ego_card×2`；
`shot_latest1.png` 同样正确。`shot_latest4.png` 是“5 人格”排布，同一张 `persona_card`
匹配到 4/5（最左一张卡框亮度不同，0.56 分贴着阈值），说明**同一排布换颜色/亮度**时
要放宽阈值或单独导出一套该样式的卡，而不是靠调低全局阈值硬凑。

结论：**排布判定以“按基础卡命中数组合”为主**，进场前按卡包/奖励类型（5 选 2 / 7 选 3）
判断只作为先验；两者一致时可信，不一致时以画面识别为准。

推荐的工作流：

1. 游戏窗口化 2560×1440，进入图式构筑某一位面；
2. `schemacraft shot --window LimbusCompany --out shots/plane1.png`；
3. `schemacraft roi --image shots/plane1.png --prefix node_event`，圈出几种事件格、精英框、
   休息格、boss 框、右下 HUD（剩余投掷次数/骰子点数/图式编号）；
4. 之后用模板匹配把这些位置映射成 `Observation`（见 `docs/INTEGRATION.md` 的 P1 部分）。

## 故障排查

| 现象 | 处理 |
| --- | --- |
| 整帧全黑 | 先 `schemacraft windows` 确认真实窗口；改用 `--backend desktop`；确认游戏是窗口化/无边框而不是独占全屏 |
| 尺寸显示 1706×960 | DPI 感知没生效（被别的进程先设置过），本工具会在启动时重设；仍不对请重启脚本 |
| `WindowNotFound` | 窗口标题/类名不匹配；用 `schemacraft windows` 查标题或加 `--exe LimbusCompany.exe` |
| ROI 工具起不来 | `schemacraft roi --check`；缺 Pillow 时 `pip install -e ".[capture]"` |
| 录制没有声音 | 本工具只录画面；需要声音请用系统录制工具，或后续加 `--audio` 设备支持 |
| 录制帧率上不去 | PrintWindow 的 GDI 上限；降低 `--fps`，或等待 WGC 后端 |

## 路线

- [x] PrintWindow 抓帧 + 桌面回退，任意显示器、无焦点
- [x] 窗口限定录制（连续 / 最近 N 秒环形缓冲）
- [x] ROI 标注、模板导出、LCWA 边车兼容
- [x] 三个双击即用的 GUI（整图 ROI / 框选模板+蒙版 / 一键录制）与 `.cmd` 启动器
- [ ] WGC（Windows Graphics Capture）后端，用于 60 fps 录制与最小化抓帧
- [ ] 模板匹配感知层：把 `templates/` 与图结构转成 `Observation`（P1）
- [ ] 多显示器 / 不同分辨率下的模板缩放策略

> 说明：本项目不读写游戏内存、不注入、不修改游戏文件，只用公开的 Win32 截图接口。
> 在线游戏自动化可能违反用户协议，请自行评估风险。
