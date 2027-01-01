# 更新日志

## [v0.1.19]

- 高级设置三张表格固定表头。补充人格层数标记、人格和 E.G.O 自建策略的更新说明。
- E.G.O 支持搜索和等级筛选。筛选后拖动只改变可见条目的相对顺序，未显示的条目保持原位。
- 卡包列表改为拖动排序。卡包排序和预存残片两项集中显示，默认开启，保留自建策略已保存的选择。
- 更新下载进度固定显示在日志顶部。跨版本时尝试串联差分包，按实际下载量显示总大小。旧版客户端仍按旧逻辑更新。

## [v0.1.18]

- 抓图连续失败超过 5 秒才显示等待提示。短暂中断恢复时不再刷屏，仍会立即重试，最多等待 60 秒。
- 地图缺少一条连线且能推断唯一相邻目标时尝试点击，未进入则重新读图。
- 精锐奖励选卡和确认后，若 10 秒仍在原页，每隔 5 秒尝试重新选卡并确认。
- 统一运行时画面和输入坐标换算，改进小尺寸下的周常数字、结算、卡包和事件识别。其他分辨率仅完成截图回放，仍待完整实机验证。

## [v0.1.17]

- 新增首次启动公告，可隐藏至下一次重要公告，也可从主界面重新打开。
- 首次安装和混用文件夹时启用独立数据目录，保留旧文件。除 2560×1440 外的分辨率标记为未测试。
- 移除第四层手动接管。第五层手动接管仅单次构筑生效，任务在首领战进入页结束。
- 最终结算与经验结算点击未生效时重试。更新失败时提示手动覆盖方式。

## [v0.1.16]

- 卡包与精锐奖励的名称识别失败时，上下各扩展 5 像素再读。日文名称支持合并三行，日语版仍待实机验证。
- 改进「Девять协会 北部3科」在字号、行距和换行位置变化时的识别。
- 人格试选已取消但底栏无法确定唯一候选时，标记为 unknown 并跳过。未能取消试选或剩余可选人格不足时仍会停止。

## [v0.1.15]

- 精锐第一项按换下人格的费用和同步等级计算分解返还，换入人格继承原同步等级，再按新费用结算库存与返还。旧存档不会自动补算历史差额。
- 精锐第二项区分新增和替换，替换时优先按弹窗左卡等级计算返还，以右卡等级作为起点。
- 改进卡包姓名、HE 稀有度与残片数字识别，修复部分 1 人格 2 E.G.O 卡包两张人格都读不到的问题。
- 修复低分辨率初始选人读取空图的问题，统一换算该页的识别与点击坐标。其他分辨率仍需全流程实测。

## [v0.1.14]

- 选包时分离前后排等级数字的蓝色光晕，修正部分 5 级卡包被识别为 3 级的问题。
- 拆包后以奖励页等级为准，等级差异只记日志，保留领取名额和预选状态检查。

## [v0.1.13]

- 每次刷新卡包后重新比较前后排，优先刷新当前最弱的前排卡包，同一位置可连续刷新。
- 开启防小指良砍队友后，首次编入蜘蛛巢之刃良秀时先按优先级重排，再按实际编队位置设置防御策略「不使用」。
- 支持从地图上的「开始编队」入口恢复战斗流程，校验战斗详情及队伍栏，避开滚动背景。

## [v0.1.12]

- 修复事件页首行悬停高亮导致无法选择拒绝的问题。未读到退出文字时滚动选项并重读，在已知普通事件中依次尝试第四、第三项和同行确认，特殊事件只尝试第四项。按位置操作可能选到非拒绝选项。
- 地图节点入口日志改为“进入表象确认页”。

## [v0.1.11]

- 寻路时对未识别出图标的蓝色候选增加面积复核。以 2560×1440 画面为基准，在 120×120 区域内至少需要 4000 个蓝色像素，减少背景灯光造成的假格和无效连线。已识别出图标的格子保留，避免误删较暗或被遮挡的节点。

## [v0.1.10]

- 实机任务运行时自动请求 Windows 保持显示和系统唤醒，暂停或结束后释放请求。
- 修正地图蓝色背景误判。落点点击后若骰面和剩余次数未变，每隔约 5 秒重新定位。连续两次无法核对原落点时，使用同一骰面重新寻路，保留 60 秒总时限。

## [v0.1.9]

- 适配游戏版本 1231。按原人格费用和同步等级计算替换返还、升级消耗及休整所需泛用残片。第四层持有上限调整到 12 人。
- 第四层起优先考虑目标人格权重及前排位置。调整预存残片、刷新和选卡策略，罪人专属包跳过重名试选。
- 每层投骰后尝试记录首领位置。图标未完整显示时继续寻路，之后再次尝试。调整悬停干扰、按钮颜色、精锐残片和日语通行证升级弹窗的识别。
- 更新编队及防御策略按钮位置，保留游戏内的 E.G.O 自动释放设置。
- 高级设置新增更多设置页和报错日志清理。内置策略统一标为【默认】，可新建副本调整。更新时为自建策略补充新增条目。

## [v0.1.8]

- 放宽入口、地图、战斗、奖励、休整、事件和结算等界面的文字判断。固定标题可容忍少量漏字或错字，兼容全角字符、标点、大小写及部分形似字母和数字。
- 改进 E.G.O 在替换、卡面和所选项目栏的识别。短按钮仍区分确认与取消，领取名额、数字和结算结果仍独立核对。

## [v0.1.7]

- 修复 E.G.O 替换弹窗因间隔符或字母误读而卡住的问题。按替换按钮位置区分弹窗，同一弹窗停留 5 秒后重试点击，不重复计入替换次数。
- 抓图偶发失败后先立即重抓，连续失败时再提示并记录错误原因。

## [v0.1.6]

- 助手空闲时，如存在暂停记录或待核对的操作，底部会显示“清除记录”。确认清除后可重新启动任务，游戏进度不变。

## [v0.1.5]

- 增加浅色、深色和跟随系统三种界面主题。默认跟随 Windows 应用模式，基础设置、日志与高级设置同步切换。
- 地图缩放未生效时每隔 5 秒重试，最长等待 60 秒。确认地图缩小后再投骰。

## [v0.1.4]

- 精锐成长加入五人居中布局，四人布局按间距推算，尚待实机核对。修正日语残片标签误读。
- 精锐替换与编入都能提升人格时，优先选择目标权重更高的一项。同权重沿用收益比较。
- 网络重试保留右侧每两秒一次，每十秒补试一次居中位置。窗口最小化或抓图失败时尝试恢复并等待最多 60 秒。
- 加入日语（未测试），保留中文默认设置。优化卡包刷新、同名试选、第五层泛用残片使用。
- 出错时沿用已有续跑机制。保留游戏页面，重新启动后点击“继续”。如果无法抓图，可能无法保存续跑点。

## [v0.1.3]

- 初始选人页通过两排罪人按钮与编队计数识别。当前显示的罪人和计划首选不同时，也能正确进入选人流程。
- 仅连续确认手动编队页的“选择出战人格”按钮后才补点，避免误选卡面。

## [v0.1.2]

- 主界面和高级设置的下拉框不再随滚轮改变选值，列表与页面仍可滚动。
- 初始选人按人数和经费复核，漏点优先补点，仍失败时清空重选。战斗编队逐位核对人数，必要时重排。两种流程均最多重做两轮。
- 鼠标占用导致点击未发送时重新等待，服务器连接中延后复核上一步。
- 适配精锐成长单行布局，休整成长项不可选时改选额外投掷。兼容“保管”与“常规遭遇战”文本。

## [v0.1.1]

- 适配标记改为 1224，标题仅显示前三段助手版本号。
- 启动时自动检查更新，日志显示新版和下载大小。任务运行期间可下载，空闲时询问是否重启安装。

## [v0.1.0] 首个公开测试版

- 新增手动检查 GitHub 更新、增量补丁回放、安装前校验和本地旧版备份。

- Windows 独立 EXE、应用图标、适配版本标识和系统任务通知。
- 内置「黑堂挂机」人格权重预设，保留独立的 E.G.O 和卡包配置。
- 核对 200 个人格费用，增加卡包顶栏与编队冲突时的复核。
- 诱惑第 3 项缺少人格名称时按新增人格处理，选第 4 项跳过。
- 支持在中文界面下暂停、保存现场并从已确认的进度继续。

## 内部开发记录

以下为公开发布前的开发版本，使用旧编号。

## [0.50.36] - 2026-12-26

- 默认实时锁定游戏客户区尺寸。点击、拖动只向游戏窗口发送消息，操作时会短暂移动系统光标。请保持游戏窗口化且不要最小化。
- 地图滚轮临时切换到游戏前台，逐格检查窗口归属。小幅光标移动可容忍，偏离时等待并重新定位。
- 适配新版休整和精锐奖励布局，修正初始编队、俄文混排姓名、残片切换和短骰程折返。
- 局内操作中断时保存续跑点。已有待核实预写时优先核实预写。

## [0.50.33] - 2026-12-25

### Changed

- 初始编队第一页（场景 `入口+初始` 的步骤 `3_1`）不再检查「随机编队/手动编队」标签或随机编队按钮；只凭左上角「初始编队」字样判定，随后直接点击「手动编队」（`sign_ocr_3`）进入手动编队页。随机编队已占用时也不会再识别失败。
- 同步更新开发截图目录与打包场景目录两份 `rules.json`，新增规则测试 `tests/test_initial_team_rules.py`。

## [0.50.32] - 2026-12-24

### Fixed

- 卡包选择页兼容新版纵向布局：标题上移 144px、后排「此房间的卡包列表」与刷新次数下移 144px；`pack` 同时识别旧/新两套位置并读取后排查卡与刷新次数。
- 后排关键词 OCR 误识纠正（如「宸号人 / 震号人 / 振号人」→「震颤」）。
- `maploop` 首次下滚轮后仍无法定位当前位置时，每 2 秒重试一次下滚轮，最多 5 次（此前 3 次且 0.8 秒冷却）。

### Changed

- 开局进入地图的等待由 10 秒改为 5 秒。
- 主界面「游戏画面」下拉新增 1920×1080 / 1600×900 / 1280×720，并新增「自动锁定画面尺寸」：运行期间后台持续检测，客户区与所选尺寸不一致时自动 `SetWindowPos` 调整；`flow-boot` 新增 `--resolution` / `--lock-resolution`。
- 非 2560×1440 的 16:9 游戏帧统一缩放到 2560×1440 参与识别，点击时按实际客户区尺寸换算比例。
- 主界面日志首行新增提示「请在图式构筑首页开始任务，如有未完成的图式构筑需先结束。」

### Tests

- 新增 `tests/test_resolution_lock.py`（7 例）；更新 `tests/test_map_entry.py`、`tests/test_maploop.py`、`tests/test_pack.py` 覆盖 5 秒等待 / 5 次滚轮重试 / 双布局卡包页。

## [0.50.31] - 2026-12-24

### Fixed

- 精锐奖励「替换人格」详情页改为主体同口径的模糊匹配：多套 OCR 掩膜 + 名册词典 + 默认 0.55 阈值
  （此前详情页只做单次 OCR 且要求 0.80/0.70，`囟叶公司E.G，0：黄蜂〖变调〗` 这类 OCR 噪声会直接停流程）。
- 替换详情页读卡/匹配失败时不再停止：主页面与详情页按同一顺序位置对应，
  `[读取错误]` 上报后按主页面 `target_slot` 的位置点选；主页面候选不唯一/未匹配也只提示不中断。
- 主页面待选卡布局判断加入 cost 分数兜底（真实卡位 0.9+ vs 错位 0.5–0.77），单张卡名读坏不再把 3 张误判成 1/2 张。

### Changed

- 精锐替换详情页回归样例：`dist/用户端/failures/20261224_001030_084087_51880/screen.png`（第 3 张 10514 恢复可识别）。

## [0.50.0] - 2026-12-20

### Added

- 自动地图循环接入 `flow/session.py`（monitor/supervise）与 `flow/maploop.py`：
  - 连续两帧稳定识别地图后，问号且有余量时只点一次骰子；等数字 1–3 稳定并核对次数变化，已投数字直接规划（含剩余 0 的最后一投）；
  - 骰子后先定位当前格，缺失时有限缩小地图并重新扫描；`scan_map → prepare_route_scan → build_model → parse_scan` 后按层选 `full`（1–3 层）/`balanced`（4–5 层），每次只点一个可达落点；
  - 点击后等进入节点或当前位置变化后才记账；记录本层 visited/rest_done，换层或新局清空；第 5 层首次进入时记录一次首领相对格位（仅作方向提示，不点击预测坐标）；
  - 支持 route_mode 从 GUI/options.build_flow_command → CLI `flow-boot --route-mode` → `supervise(...route_mode=)` → monitor 透传。
- `flow/assets/map` 纳入全部地图模板（current/current_boss/boss/boss_sp/special/blue_*/gray_* 等），`mapmodel` 与 `mapscan2.RED_TEMPLATE_DIR` 统一指向包内资源。
- `SchemacraftAssistant.spec` 改为相对路径并收集 `flow/assets`、`perception/assets`。
- 新增 `tests/test_maploop.py`（8 例），并在 `tests/test_app.py` 补 route_mode 透传断言。

### Fixed

- `tests/test_run_updates.py::test_supervise_recovers_before_new_entry` 的 monitor stub 兼容 `route_mode` 关键字。

### 未发布（保留 Codex 累计条目）

- 通关奖励第 2、3、4 层接入罪人卡包。高级设置置顶开局指定人格，按不同罪人的目标人格排序和本局持有情况选包。

- 前三层全清策略先走休整旁的战斗岔路，能跨过事件时直接落在战斗格，清完后再进首领。修正当前格被吸附到首领、连走时未记录休整的问题。

- 第一层通关奖励接入成长选人。按固定罪人编号排除禁选卡，优先开局指定罪人，再比较人格权重、升级所需残片和策略顺序。

- 自动开局成功后写入本局人格与基础 E.G.O.。未编入罪人可预存残片和 E.G.O.，首次领取人格及后续获得残片时自动结算同步等级。
- 卡包探测识别人格及 E.G.O. 替换弹窗，遇到弹窗停止点击。

- 卡包前后排分开识别蓝色类别文字和白色数量，选包页及奖励页分别读取刷新次数。
- 人格残片与罗马数字等级一致时才记录，E.G.O 不记录残片数量。调整人格 cost 取图范围。
- 精锐替换详情按人格和 cost 核对候选，无法唯一定位时停止。
- 地图扫描输出额外投掷次数，route-plan 优先使用手动参数，其次使用截图读数。

## [0.49.0] - 2026-12-17

### Added

- 精锐奖励「人格出战/编入」支持残片经济与替换弹窗等级读取：
  - 替换旧人格时，旧人格分解为等级数残片；新人格等级取自替换弹窗（黄色罗马数字，`read_replace_levels`）；
  - 残片口径与「成长」选项的 +3 残片比较：`old_level - 3 + U(new_level) - U(old_level)`（U=0/2/5/8）；
  - 主页面阶段读不到等级时先以 `enlist` 打开替换弹窗，读等级后重新决策；不划算则点「取消」回主页面改选替换/成长；
  - 编入人格为未拥有罪人或满员时，替换队内最低分人格（不再一律按上限拦截）。
- 卡面实战 cost 覆盖默认权重（权重==图鉴 cost 时使用卡面显示值，如 11214 实战 5、10208 实战 3），
  名字匹配不再被 cost 硬过滤；`flow-elite` 新增 `--team-levels/--team-costs/--enlist-old-level/--enlist-new-level`。
- 替换弹窗读取旧/新同步等级与取消按钮（`flow/replace.py`）。

## [0.48.4] - 2026-12-16

### Added

- 图式层数自动记录（`flow/plane_record.py`）：首领战报告退出后若进入「图式通关奖励」页，
  自动把本地记录的图式层数 +1（1→2、2→3、3→4、4→5；第 5 层通关即结束，不增加）。
  - 同时更新 `.agent_work/runs/current.json`（RunState.plane）与
    `.agent_work/runs/team_state.json`（只改 plane，保留 formed_plane 以便跨层重排判断）；
  - `flow-report` 在确认「确认」并离开战斗报告页后检测通关奖励页并推进（幂等）；
  - `flow-clearance` 实机运行时也会幂等同步一次（已由 report 推进则跳过）；
  - `flow-elite` 未指定 `--capacity` 时按当前图式记录推断编入上限（5/7/9/11/12）。
- 新增 `tests/test_plane_record.py`。

## [0.48.3] - 2026-12-16

### Added

- `flow-clearance` / `flow/clearance.py`：首领战后的「图式通关奖励」页读取与选择。
  - OCR 标题「图式通关奖励」+「确认」判定页面（兼容第4层带副标题的布局）；
  - 选择规则：第 1、4 图式选 card_2，第 2、3 图式选 card_1；点卡后检测右下角确认按钮变蓝，
    再点确认进入下一页（`--apply` 实机执行，`--image` 离线读取；暂未做实机测试）。
- 新增 `tests/test_clearance.py`（卡位映射、按钮/卡中心、两张截图页面识别、蓝态检测）。

### Changed

- `flow/replace.py` 不再区分「替换人格 / 替换E.G.O」：标题区 OCR 含「替换」后，
  直接 OCR 两个按钮文字窄框（人格 (1368,1069,169,55)→ (1452,1096)，
  EGO (1370,1024,199,57)→ (1469,1052)）并点击「替换」。

## [0.48.2] - 2026-12-16

### Fixed

- 「替换人格」详情页不再写死 3 个待选卡坐标：按卡片顶部亮边框分段动态检测 2/3（及 1）张待选卡，
  `replace_detail_center(bgr, slot)` 改为按检测结果点卡片中心（1_2=2 张、2_2/3_2=3 张通过）。
- 新增 `flow/replace.py`：OCR 识别「替换人格 / 替换E.G.O」确认弹窗，点 `ocr2` 的「替换」按钮
  （人格按钮中心 (1480,1095)、EGO 按钮中心 (1480,1045)），可用 `read_replace_dialog(bgr)` 调用；
  `flow-elite --apply` 在确认/详情页确认后循环处理弹窗。

## [0.48.1] - 2026-12-16

### Fixed

- cost 数字识别在压暗卡片 / 被切边卡片上的误读与漏读：
  - cost 裁剪框向外扩 10px（精锐奖励 card2 扩 8px），避免数字右侧被切；
  - `rewardpick.read_cost_digit` 改为多通道（灰度/B/HSV V/蓝优势/白字）细阈值扫描
    （灰度 40..215 步长 3，B 40..215 步长 4），按数字连通域（面积/高宽比过滤）逐个
    与 0-6 字形模板匹配取最高 IoU；
  - 卡包内容 45 张人格卡 cost 全部读出（旧版 44/45 且多处误读），精锐奖励三张
    截图和实机画面 cost 全部正确。
- 新增 cost 读取回归测试（压暗深蓝 1/0/2、切边 3）。

## [0.48.0] - 2026-12-16

### Added

- `schemacraft flow-elite`：精英关卡「精锐奖励：选择」页读取与决策。
  - 读替换人格（s1 当前 + 1–3 张待选卡，自动区分 folder1/folder2 布局）、
    编入人格（card_2 ocr1/ocr2，含「已达编队上限」判定）、确认按钮蓝态。
  - 按权重策略 JSON（`data/strategy/weights/<name>.json` / `data/strategy/base/<name>.json`）
    计算替换/编入的优先级提升，无正面提升时选择成长；`--apply` 可点击选项并确认，
    替换时自动进入详情页选择目标待选人格并二次确认。
  - `--team` / `--capacity` 传入当前编队人格 id 与上限，用于编入评估；
    `--image` 离线读取，`--json` 导出。
- 实测主界面点击待选人格卡→确认变蓝→确认→替换详情页→选择目标卡→确认→返回地图。

### Fixed

- `flow/rewardpick.py::read_cost_digit`：同时尝试 HSV 与灰度阈值，修复蓝色底/压缩
  导致 cost 数字（如 W公司 3级 清扫组长 cost3）读不出的问题。

## [0.47.0] - 2026-12-16

### Added

- `flow/plane5.py` + CLI `flow-plane5`：第 5 图式进入后投完第一步骰子时，用
  标题 OCR（第5图式）+ 当前位置质心 + 第五层首领标记/首领格质心 + 格距
  （当前与蓝格的正交相邻距离聚类，回退 197px）计算首领格相对当前的网格偏移
  （右/左 dcol、下/上 drow，屏幕 y 向下）。
  - `measure_plane5` / `offset_from_centroids` / `estimate_step_from_nodes` /
    `boss_grid_position`；结果用 `record_plane5_hint` 只记录一次到
    `.agent_work/runs/plane5_hint.json`（`--force` 覆盖，`--roll` 会先点骰子）。
  - 离线 5层特殊说明/1.png：右1、下2（dx=194, dy=391, step≈197）；
    实机投骰后同帧结果：右1、下2（dx=191, dy=395, step≈200）。

### Fixed

- `flow/rewardpick.py`：
  - 名册词典纠错兜底：`_ocr_name` 多掩膜 OCR 后按与名册名称（人格/EGO）的
    最高相似度挑选结果（最佳<0.90 再尝试原图/2倍放大），修复白掩膜失败文本
    （如“右浪于队老大”）抢占结果的问题；`clean_name` 支持 NFKC、去 SEASON 行、
    E.G.O 变体、协会前缀（C/L/b 等→し协会）、恼叶公司→脑叶公司等。
  - `parse_selected_actions/_find_sinner`：罪人别名 + 滑窗模糊匹配兜底，
    `_ocr_selected_text` 多掩膜挑解析最可信的“所选项目”文字，覆盖 4 种反馈；
    实测：编入李箱 / 替换良秀的人格 / 装备鸿璐的E.G.O / 替换以实玛利的E.G.O（均正确提取罪人）。
  - 新增相关测试（test_rewardpick 3 例、test_plane5 5 例）。

## [0.46.0] - 2026-12-16

### Added

- `flow/rewardpick.py` 支持全部六套拆包奖励布局（2560×1440 基准）：
  `1sinner1ego` (1+1)、`1sinner2ego` (1+2)、`2ego` (0+2)、`2sinner` (2+0)、
  `2sinner1ego` (2+1)、`3sinner` (3+0)；`layout_for` 按 (人格数, EGO 数) 精确映射，
  `3ego` 不录入且返回 `None`。
- `卡面名称识别` 的四种「所选项目」反馈文字全部覆盖并补测试：
  编入李箱、替换良秀的人格、装备鸿璐的E.G.O、替换以实玛利的E.G.O。
- ROI 标注：六套布局的手画卡片框已转换为带子框的父框（`parent_boxes.json` /
  `child_boxes.json` / `*.roi.json`，缺失的父框模板已从截图补裁）。

### Fixed

- 人格残片子框扩宽到能容纳「泛用残片+N」。
- 名册中 cost 为 null 的人格不再被 cost 过滤掉；被选中/压暗导致 cost 读错时
  无候选会自动退回不按 cost 过滤。
- `flow-reward --layout` 支持六套布局名，`auto` 会在全部布局中择优。

## [0.45.0] - 2026-12-15

### Added

- `schemacraft flow-reward`：拆包后的奖励选择页读取（1sinner1ego / 2sinner 布局）与点击探测。
  - 页面判定：刷新概率（sign_ocr_1）+ 确定（sign_ocr_2）；卡包等级 sign_ocr_3（蓝字模板数字）；
  - 人格卡：编队/替换标签、残片数、白字名称（忽略蓝色 SEASON）、同步等级（黄色竖条 I–IV）、cost（蓝字模板数字），并匹配名册得到罪人+人格候选；
  - EGO 卡：顶栏是否有「替换E.G.O / E.G.O残片+N」（判定同罪人同等级已持有）、稀有度（TETH/HE 等多阈值+相对阈值 OCR）、名称（白字）匹配名册；
  - 确定按钮蓝态：B−(R,G)max 深度/占比阈值；所选项目文字解析（编入 / 替换人格 / 装备 E.G.O / 替换 E.G.O / 残片，取最后一项即刚点的卡）；
  - `--probe identity:N|ego:N` 实机点一下读所选项目、再点一下取消（重名人格/EGO 确认罪人用）。
- `flow/rewardpick.py` 与 `tests/test_rewardpick.py`（7 例）。
- 实机验证：流血 3 级 1sinner1ego 页正确读出 3 人格 + 2 EGO 全部字段；点 EGO1 出「装备鸿璐的E.G.O」、再点取消；选人格2+EGO1 后确定由灰变蓝（深度 5.4→70.3），再点两次恢复灰。

## [0.44.3] - 2026-12-15

### Fixed

- 红块检测先做 21×21 闭运算，避免“?”图标把特殊事件格的红 splash 切成多块导致漏检；
- 红块 x 上限放宽到 2450，右侧边缘的五层提示不再被漏掉；
- 无蓝格、仅特殊事件格可走时 `scan_map` 现在能识别：`特殊事件格 (1475,774)`、`五层提示 (2300,881)`、无首领。

## [0.44.2] - 2026-12-15

### Added

- 地图红块区分“首领格 / 特殊事件格”：`mapscan2.scan_map` 用 `special.png` 与 `boss.png`
  在红块附近匹配；红底“?”特殊事件格归为 `special`（新字段 `MapScan.special`），不再误判为首领。
- 更新 `.agent_work/tools/templates/special.png` 为 12/15 实机截取（65×65），旧模板备份到 `_backup_20261214/special_old.png`。

## [0.44.1] - 2026-12-15

### Added

- 高级设置 E.G.O 表下新增第三条备注：优先选取 E.G.O 说明（每个罪人每个等级 E.G.O 限一个，
  选取后会忽视原来是否存在该等级的 E.G.O 进行优先获取/替换）。
- `tools/sim_shard_strategy.py`：人格分解/替换/升级策略的蒙特卡洛模拟（供策略评估参考）。

## [0.44.0] - 2026-12-15

### Added

- 基础设置新增「首领奖励优先人格卡包」：第 3/4 图式两个罪人下拉框
  （配置字段 `boss_pack_sinner_3/4`，传给 `flow-boot --boss-pack-sinner-3/4`）。
- 高级设置 E.G.O 表新增「优先选取」勾选列（`PackWeights.ego_priority`，同罪人同等级互斥）。
- 记录权重策略更新规则（旧策略末尾追加 / 默认模板对应组最前插入），并写入 docs/APP.md 与 data/roster/README.md。

### Changed

- `10516 黑兽 - 巳 魁首`、`11018 醉手夜客` cost 补为 6；默认模板 `data/strategy/base/default.json`
  中二者排到 weight-6 组开头，`20811 污血泣泪` 排到 E.G.O 列表最前。

## [0.43.0] - 2026-12-15

### Added

- 名单新增 2026-12-10 实装内容：`10516 黑兽 - 巳 魁首`（默尔索，000）、
  `11018 醉手夜客`（辛克莱，000）、`20811 污血泣泪`（以实玛利，WAW）。
- `scripts/build_roster.py` 支持仅有详情页、尚未进 wiki 一览表的新人格，并在重建时保留已有 cost。

## [0.42.0] - 2026-12-15

### Added

- 高级设置人格权重栏新增筛选条：文本筛选（罪人/人格名/id）+ 权重筛选（全部/0–7）+
  清除筛选按钮 + “显示 N / 总数”计数；筛选后拖动仍按完整策略表定位目标行。

## [0.41.0] - 2026-12-15

### Fixed

- 高级设置「新建…」不再因 `AdvancedPage._root` 遮蔽 Tk 的 `_root()` 而报错（改为 `_root_dir`）。
- 高级设置人格权重说明改为“默认策略按人格cost、稀有度、登场日期排序”。
- 高级设置「新建…」：命名框同名/非法/空名提示重输；确认后立即在 `data/strategy/weights/`
  写入默认策略 JSON；重量策略下拉过滤掉无法加载（格式错误）的文件。
- 高级设置「导入…」：格式不匹配时提示“格式错误”，不切换当前策略、不加入下拉。
- 高级设置 E.G.O 表下新增两条备注（不会自动释放 E.G.O；不记录及强化 E.G.O 等级）。

## [0.40.0] - 2026-12-15

### Changed

- 主界面基础设置中，罪人/优先罪人/优先人格的选择由弹出窗口改为内嵌下拉框
  （Combobox，readonly），去掉「选择罪人…」「选择人格…」「4 选 1…」「选该罪人人格…」按钮；
  初始罪人下拉自动排除其他槽位已选；优先人格下拉只列优先罪人的全部人格（按 cost、稀有度、编号排序）；
- 每行仍保留「清除」按钮。

## [0.39.0] - 2026-12-15

### Changed

- 基础设置：删除「选择初始人格」区；4 个初始罪人只选罪人，优先罪人 4 选 1 后单独选其人格；
  `--team` 仍为 `03,02,05,10` 顺序，优先人格走 `--priority 03:名`。
- 文案：寻路模式改「尽可能保证」「按不同层图式位面」；额外选项标题加「（连续通关不建议勾选）」
  与结算等待备注。
- 底部按钮改三排：保存配置 / 高级设置 / 居中放大的「启动脚本↔停止脚本」切换按钮。
- 高级设置默认排序：人格 cost 降序 → 稀有度 3>2>1 → 实装顺序（编号末两位）→ 编号；
  E.G.O 稀有度 WAW>HE>TETH>ZAYIN → 实装顺序；手动调整不受影响。
- 基础权重模板独立存放 `data/strategy/base/default.json`；新建/首次打开策略从 base 拉取，
  不再与用户 `data/strategy/weights/default.json` 混淆。
- 基础/高级页切换、基础页未保存点「启动脚本」时弹窗「存在未保存配置，是否进行保存」。
## [0.38.0] - 2026-12-15

### Fixed

- 基础设置拆成「初始罪人（4 个）」和「选择初始人格（按罪人过滤、4 个）」两步：
  上面的选择器只选 12 罪人之一，下面按已选罪人展示并选择其人格；清除人格保留罪人。
- 启动前校验：4 个罪人已选且各选好一个人格、罪人/人格不重复。
- 重新打包根目录 `SchemacraftAssistant.exe`，包含「高级设置」页与新基础设置布局。

## [0.37.0] - 2026-12-15

### Added

- 高级设置页（主界面「高级设置」按钮整页切换，基础设置切回）：
  - 权重策略：下拉选择、导入 JSON、新建；保存写入 `data/strategy/weights/<name>.json`；
  - 人格权重表：罪人+名 / 稀有度 / cost / 权重 0-7（默认=cost，± 调整）/ 拖动排序（只在同一权重内）；
  - E.G.O 权重表：罪人+名 / 等级 / 拖动排序（仅优先级）；
  - 只有点「保存」才落盘。
- `app/strategy.py`：`schemacraft.pack-weights/1` 格式（identities: [{id, weight}] 权重降序；egos: [id] 有序），
  `merge_roster` 在新旧版本之间按 id 合并补全（新人格默认权重=cost、新 EGO 追加末尾、未知 id 保留）。
- `tools/app_advanced.py`、`tests/test_strategy_weights.py`（8 例）。
- `app/config.py` 新增 `strategy` 字段（旧配置兼容）。

## [0.36.0] - 2026-12-15

### Added

- `schemacraft flow-pack`：卡包选择页识别（前排 3 / 后排 3 的等级、关键词、人格/E.G.O 数量、刷新次数），
  按「等级优先 → 同等级人格数多 → 属性关键词」选包；4/5 层且刷新次数≥6、后排最高 5/6 级、
  前排最高 4/5 级时，从最低级前排卡包刷起（每包一次），刷出高等级包即停。
- `flow/pack.py`：屏幕矩形、蓝/白数字模板匹配、关键词清洗、奖励对应判断、`read_pack_screen` / `plan` /
  `run_pack_flow`（点击卡包→拆开卡包→进入奖励页，`--dry-run` 只读不点）。
- `tests/test_pack.py`：6 个用例（选包排序、刷新计划、关键词/计数清洗、后排对应、流程模拟）。

## [0.35.0] - 2026-12-14

### Added

- `schemacraft flow-report`：战斗报告页轮询（每 3s，默认 300s 超时）
  - OCR `sign_ocr_1` 含「战斗报告」且 `sign_ocr_2` 含「确认」即判定成功；
  - 点击确认按钮中心，1.2s 后确认报告页已关闭（`--no-click` 只看不点，`--image` 离线判断）。
- `flow/report.py`：`compact_texts` / `is_report`。

### Fixed

- 战斗报告 ROI `sign_ocr_2` 原框只框到按钮文字的一部分（OCR 读空），扩到
  `(2100,1245,350,110)` 并同步 `points` 后可稳定读出「确认」。

## [0.34.0] - 2026-12-14

### Added

- `schemacraft flow-form`：编队页自动编队
  - OCR 判定编队页（重置选择/开始战斗/参战人数 3 中 2）；
  - 读「参战人数 N/N」；N>0 时点重置选择 → 弹窗确认 (1484,926 基准坐标) → 核对 0/N；
  - 按权重顺序（priority → cost → 罪人编号）依次点击 `card_1..12`；
  - 核对计数回到 N/N → 写本地 `team_state.json` → 点「开始战斗」（`--no-start` 跳过）。
- `flow/formation.py`：分层前台/编入人数（5/6/7/8/8、5/7/9/11/12）、权重重排、
  重排触发判定（首次超编、新编入权重更高、同罪人替换、替换后超战斗人数），`team_state.json` 持久化。

### Notes

- 人格权重目前是占位（priority → cost），等待后续用户自定义权重面板接入。
- 实机验证：0/8 起按 [3,6,4,7,8,10,5,2] 点卡 → 8/8 → 开始战斗 → 进入战斗 TURN 1。

## [0.33.0] - 2026-12-14

### Added

- `schemacraft flow-enter`：点地图节点 → 等 OCR `ocr_2` 出现「进入表象」→ 点该按钮 →
  确认页面已切换（`ocr_2` 不再含进入表象）。
  - `--image` 离线判断；`--node X Y` 指定节点；默认取扫描到的第一个蓝色节点；
  - 实机验证：第 3 图式点蓝色战斗格 (1189,477) → 进入表象 (2248,1290) → 编队页。
- `flow/screens.py` 支持 `ocr_N` 命名的文本区域（原来只认 `sign_ocr_*`）。

### Fixed

- 「战斗流程/1进入界面」的 `ocr_2` 区域此前没被当成文本区读出来。

## [0.32.1] - 2026-12-14

### Added

- 第二套当前位置模板 `current_boss.png`（55×55，灯徽+红框，首领格上；
  `locate_current` 在 current/current_boss 间取最高分）。
- 实测：首领格帧 current_boss **1.000**（current 0.910）；普通帧 current **0.946**
  （current_boss 0.844）。

## [0.32.0] - 2026-12-14

### Added

- `schemacraft flow-boss`：无蓝格状态下的首领流程——识别「头目遭遇战」页
  （`sign_ocr_1` 含“头目遭遇战”即成功）；否则扫描地图、环扫邻格首领、点击，
  轮询最多 8 次确认进入遭遇战。
- 离线自检：`flow-boss --image <截图>` 只判断“是不是头目遭遇战页”。
- 场景资产：`地图相关/页面/无蓝格首领判断/shot_001`（OCR 区域 sign_ocr_1/2）。

## [0.31.4] - 2026-12-14

### Added

- `mapscan2.find_boss_around`：以当前位置格心为圆心、0.85~1.2 格距环扫
  红色占比（≥0.35），再按红+NCC 取最优，并用 `boss.png` 在 ±50px 内精定位。
  用于“无蓝格、首领在邻格”的状态。
- `LANTERN_DY = -47`：灯徽中心比格心低约 47px 的实机标定值。
- `build_model(..., bgr=)`：扫描里没有 boss 时自动用上述方法补一个 boss 节点。

## [0.31.3] - 2026-12-14

### Changed

- 首领格判定改为“红块 + 环带蓝线（45~95px）”：场上没有蓝色格时也能认出首领
  （此前“是否连在蓝节点上”在无蓝格状态下必然失败）。
- 红块候选加 ROI/尺寸/亮度过滤（x 600~2300、y 120~1150、边长 ≥70、亮度 ≤175），
  排除左上“苦难”图标与右下“超额投掷”红字；相邻红块按 120px 合并。
- 新增 `mapmodel.snap_boss`：首领与当前位置相距约一个格距时，按格距吸附到整数格
  （0.8~1.25 step），供“无蓝格、当前在休息格、隔壁即首领”状态使用。

## [0.31.2] - 2026-12-14

### Added

- `flow/mapscan3.py`（**实验性，未接入主流程**）：chamfer 匹配 + 网格吸附原型，
  用于评估“不依赖 ROI 质心”的图标识别路线；旧实现保存在 `mapscan2_legacy.py`。
- 评估结论：网格吸附可用；chamfer 覆盖率 0.45~0.68，分型几乎全落到 `blue_battle`，
  暂不优于现有的“粗定位 + 局部偏移搜索”（battle 0.92 / event 0.90）。

## [0.31.1] - 2026-12-14

### Added

- `mapscan2.blue_state()`：统计当前帧蓝色占比、平均 BGR 与最深蓝（供挑「最蓝帧」）。
- `mapscan2.classify_node()`：节点图标分类前在 ±60px 内平移搜索、多尺寸取最大 NCC，
  抵消距离变换峰值质心 30~60px 的偏移（实测 fight/event 从 0.1~0.3 提到 0.92/0.90）。

### Notes

- 实测最小缩放格距 191px（更新前）→ 204px（更新后），图标外框 ~140px 未变，
  更新并没有把地图整体缩得更小；旧模板在旧图上同样只在“对齐”后才高分。
## [0.31.0] - 2026-12-14

### Added

- `flow/mapread.py`：寻路界面三读数（骰子 / 剩余投掷 / 额外投掷），
  32×48 字形 IoU（阈值 0.72）；「额外投掷」读不到即为无。
- `mapscan2` 支持宽松阈值回退；峰值阈值改为只在 `MAP_ROI` 内取，
  避免右下「剩余投掷次数」蓝条把阈值拉高；格距改用最近邻中位数。
- 死路判定：深度 ≤2 按深度给分，>2 视为正确道路（`route._path_bonus`）。
- `mapmodel.infer_boss()`：休息格唯一叶子邻居推断为首领（首领只连休息格）。

### Fixed

- `build_model` 的 `boss` 字段与推断衔接；mypy/ruff 全绿。

## [0.31.0] - 2026-12-14

### Added

- `flow/route.py`：两套寻路策略（`full` 全清 / `balanced` 保余量），含死路深度、
  休息/首领顺序、事件回避、`slack` 容忍额度。
- CLI `route-plan --graph map.json --strategy ...`：直接读 `flow-mapscan --json` 的图演示。
- `docs/ROUTE.md`；`tests/test_route.py` 5 例。

## [0.30.0] - 2026-12-14

### Added

- `flow/mapmodel.py`：把扫描结果投成网格 + 以当前位置为起点 BFS，按骰子点数算可达节点。
- `flow-mapscan --roll N`：输出当前节点与可达列表，JSON 里带 `roll/current/reachable`。
- 灰格说明（纯灰=报警告、带类型灰=本地模型兜底）写入 `docs/MAPSCAN.md`。

## [0.29.0] - 2026-12-13

### Added

- `flow/mapscan2.py`：颜色掩膜版寻路扫描（蓝格、第五层红色提示、真首领格、蓝线、格距）。
- CLI `flow-mapscan --image/--window --json --save`；`docs/MAPSCAN.md`；4 例截图测试。

## [0.27.2] - 2026-12-13

### Changed

- 选人顺序改回“**优先人格先点**（slot 1）→ 其余 3 个按队伍顺序”：
  先拿优先人格保证到手，再按顺序分配给后面的高 cost 人格（`plan_team`）。
- 更新回归测试：`test_priority_moves_to_front_then_team_order`、
  `test_priority_uses_named_card_and_budget_first`。

## [0.27.1] - 2026-12-13

### Fixed

- 选人顺序：`plan_team` 曾把「必须的卡」先选，导致游戏里槽位顺序被改；
  现在严格按队伍顺序逐人选取，`required/priority` 只影响该罪人拿哪张卡
  （新增回归测试 `test_plan_keeps_team_order_when_required_is_later` 等）。
- `--team` 支持 `03:人格名` 形式并保留名字中的空格；`--required` 可为空。

### Added

- `--priority 03:人格名`（不改变槽位顺序）；主界面「优先人格」会透传。
- `app/paths.py` + 冻结感知路径；`tools/build_exe.py` 一键打包 exe。

## [0.27.0] - 2026-12-13

### Added

- 主界面 `schemacraft app`（`tools/app_gui.py`）：左侧设置（4 个初始人格按顺序、
  优先人格 4 选 1 + 该罪人人格列表、寻路模式推荐/自定义、4/5 层手动首领战），
  右侧日志；「启动脚本」直接拼 `flow-boot` 并流式显示输出。
- `app/config.py` / `app/options.py`：配置模型（校验去重、优先人格必须在队伍中）、
  名册选项、`--team` 参数拼装、推荐路线文案。
- 启动器 `5-主界面.cmd`。

## [0.26.1] - 2026-12-13

### Fixed

- 第五层首领的常驻方位提示（红色 splash + 蓝色箭头）会被当成 `boss` 节点识别，
  导致路线里出现两个首领。现在 `drop_boss_hints()` 要求首领候选沿网格方向有连线，
  无连线的提示直接丢弃；真首领（连线分数 0.85~1.00）保留。

## [0.26.0] - 2026-12-13

### Added

- 入口页按钮判定 `flow/entry.py`：`read_entry_button()` 同时读「进入/继续」与上方的「重新开始」，
  窄框（2098）读不到时自动用宽框（2060）兜底；`wait_entry_button()` 逐帧重试。
- `flow-entry` 子命令：单帧查看当前按钮；读到「重新开始」时打印
  `前一次图式构筑未完成，请结束后再开启脚本` 并返回 2。
- `run_start`/`flow-boot` 在「打开通行证前」和「返回入口后」各检查一次按钮：
  未完成的局直接返回 7、文字读不到返回 8，避免误点「继续」。
- `tests/test_entry.py`（4 例）：进入允许、继续+重新开始拦截、宽框兜底、重试即停。

### Changed

- `rules.json` 的入口步骤改为 3 中 2（`sign_1`/`sign_2`/标题），按钮文字交给 OCR 精判。

格式参考 [Keep a Changelog](https://keepachangelog.com/zh-CN/1.1.0/)，
版本号遵循 [SemVer](https://semver.org/lang/zh-CN/)。

## [0.25.0] - 2026-12-13

### Added

- `flow-boot`：一条命令跑完整段——入口 → 通行证 → 返回 → 进入 → 随机/手动编队 →
  选人（清空/切人/找卡/点卡/校验）→ 点「构筑开始」进入构筑。
- `Selector.start_ready()` / `Selector.enter()`：用 4/4 蓝底按钮模板（`flow/assets/start_ready.png`）
  判定「构筑开始」已点亮，并点击进入；点后以「构筑开始数字读不到」作为已离开选人界面的证据。
- `select-run --enter`：选满后直接点进构筑。

### Changed

- 按用户要求**去掉卡列表翻页**：只认当前屏（高费优先卡都在第一屏），翻页逻辑与滚轮调用删除。

### Verified

- 实机 `flow-boot` 一次跑通：入口页 → 通行证（每周经验 36/1000）→ 返回 → 进入 →
  3_1（点「手动编队」）→ 3_2（无红光，跳过）→ 3_3（点「选择出战人格」）→
  4_1 选队 4/4（堂吉诃德 黑派 cost6 + 三个 LCB cost0）→ 点「构筑开始」→
  离开选人界面，进入第 1 图式（截图 `t49_entered.png`）。

## [0.24.0] - 2026-12-13

### Added

- `select-run`：实机选队（清空队伍 → 切罪人 → 找卡 → 点卡 → 校验「构筑开始 N/4」与「剩余经费」），
  写 `schemacraft.selection/1` session JSON。
- `flow/select.py`：`Selector`（`read_state`/`button_lit`/`read_slots`/`read_panel`/`find_card`/
  `click_sinner`/`ensure_list`/`clear_team`/`pick_card`），卡列表按「整页 OCR + 粘连行按卡位重切」识别。
- `flow/digits.py`：`0..6` 与斜杠模板，底部状态栏数字按连通域拆分（2/6、3/6、5/6、0/4 稳定）。

### Fixed

- `Frame.pixels` 已是 RGB，`Selector.grab` 不再二次转换（此前蓝底检测/OCR 全反）。
- 单数字状态（只有 `0/6`）时 `read_state` 的 `budget` 丢失。
- `capture/input.py` 前台化失败时用 Alt 轻点兜底（避免 `SetForegroundWindow` 被系统拒绝）。

### Verified

- 实机：清队 4/4→0/4、经费回到 6/6；选「堂吉诃德 高级定制:: 黑派 品牌经理（cost 6）」+
  浮士德/默尔索/辛克莱 的「LCB 罪人（cost 0）」，逐张校验 1/4→2/4→3/4→4/4，末张按钮蓝底兜底。

## [0.23.0] - 2026-12-12

### Added

- `select-sim`：按「必须的卡 → 最贵可负担 → 补满」模拟选队，输出滚动行数与经费变化，
  并写 `schemacraft.selection/1` 的 session JSON（`--out` 可指定路径）。
- `run/selection.py`：名册读取、同名归一化匹配、`choose_next`、`scroll_for`、
  `plan_team`、`session`。
- `flow/assets/digits/2.png`、`3.png`、`5.png`：补齐数字模板，底部状态栏 `0..6` 全部可读。
- `flow/assets/cards/persona_card.png` + `layout.json`：选人界面人格卡父框（含 cost/name 子框）。
- 字形切分支持「数字与斜杠粘连」：按列投影拆出数字本体（实测 2/6、3/6、5/6 稳定）。

### Changed

- `_binary_glyph` 去掉「宽连通域直接丢弃」的过滤，改为列投影拆分。

## [0.22.0] - 2026-12-12

### Added

- `4_1` 选人界面：`sign_ocr1..6`（兼容带/不带下划线两种命名）、`sinner_sign_1..12`；
  `rules.json` 增加 `4_1`（左上标题 + 底部两处文字，3 中 3）。
- `schemacraft flow-numbers`：用 32×48 字形模板读「剩余经费 X/6」「构筑开始 N/4」；
  模板 `0/1/4/6`，缺 `2/3/5` 时输出 `?`。
- `schemacraft flow-signer --index N`：点 `sinner_sign_N` → OCR `sign_ocr6` → 与名册
  `01..12` 的中文名比对，失败重试；实机验证 李箱 ↔ 良秀。
- `flow.ocr.read_region` 改为多倍率尝试（1×..3×），按期望文字挑最佳结果；
  解决同一文字条在 2× 能读、3× 读不出的问题。
- `ScreenBook` 在 `<图名>/` 工作目录找不到 PNG 时回退到上一级目录。

### Fixed

- `sinner_sign_*` 现在会被登记为可点击 ROI（之前 `sign_` 前缀匹配漏掉）。

## [0.21.1] - 2026-12-12

### Added

- `data/strategy/opening_blackdon.json`：把「黑唐挂机队」开局/路线/人格推荐/低费过渡候选
  落成结构化数据（`schemacraft.strategy/1`），简写对照附置信度，方便后续填权重。
- `docs/STRATEGY.md`：同一份笔记的可读版；低费过渡表由名册 `cost <= 2` 自动筛选生成。
- `tests/test_strategy.py`：校验策略 JSON 可解析、候选 id 都在名册里。

## [0.21.0] - 2026-12-12

### Added

- `flow-auto`：一次跑「入口→通行证→返回→进入→手动编队→选择出战人格」，
  支持 `--steps`、`--no-start`、`--dry-run`。
- `3_3` 步骤：在手动编队页点「选择出战人格」；`rules.json` 新增 `screen` 字段，
  允许步骤复用另一张已标注画面做识别。
- `red_roi` 状态检查：以 ROI 为圆心数圆环上的红光像素，判定垃圾桶“有队伍需清空”
  状态；点击后等红光消失（实机 0 像素 vs 658 像素，阈值 20）。
- `FlowRunner.park_cursor`：每次点击后把指针移到画面右下角 10–15px 随机位置，
  避免悬停高亮污染下一步判定。
- `roi` 工具在找不到游戏窗口时直接弹出文件选择，用截图离线标注。

### Changed

- 手动编队页 `3_2` 不再依赖 `state_*` 字形比对（受缩放抖动影响，干净帧仅 0.85），
  改为红光判定；`state_*` 仍可用于其他步骤。
- 截图按图片名分工作目录：`<图片目录>/<图片名>/<图片名>.png.roi.json`，
  模板/索引同目录，不再和原图混放。

### Tests

- 新增红光像素、`red_roi` 执行分支、`screen` 覆盖、离线图片导入等用例；
  ruff / mypy / pytest 全绿。

## [0.20.2] - 2026-12-12

### Fixed

- `roi` 框选工具修复崩溃：`roi_gui.py` 加载旧标注时把字符串 `source` 当字典解包
  （`TypeError: 'str' object is not a mapping`）。`RoiSet.from_dict` 现在把字符串
  `source` 归一化成 `{"image": ...}`，GUI 合并时再做一次防御。
- `roi` 默认窗口改为 `LimbusCompany` / `UnityWndClass`：之前默认 `None` 会选中
  `Program Manager` 桌面（5120x1600），截图和模板坐标都不对；带 `--image` 时不受影响。
- 画面尺寸提示放宽到 8px：窗口实际 2556x1440（少 4px）不再弹警告。

### Tests

- 新增字符串 `source` 的模型与 GUI 合并用例；ruff / mypy / pytest 全绿。

## [0.20.1] - 2026-12-12

### Fixed

- `flow-run` 点击后把光标停到画面中部：`3_2` 的垃圾桶悬停红晕会污染 `state_trash_off`，
  导致状态等待超时（实机验证发现）。
- `3_2` 的判定改为只看 `state_6_6`（≥0.90）与 `state_0_4`（≥0.95），垃圾桶模板仅作诊断。

### Verified

- 实机脏状态（`0/6`、`1/4`）：点击垃圾桶后队伍清空，`6/6`、`0/4` 恢复；
- 实机干净状态：`2/2 项符合 → 无需操作`。

## [0.20.0] - 2026-12-12

### Added

- **状态值检查（expect_states）**：`state_*` ROI 用字形半区比对（不是 NCC、不是 OCR），
  用于 `6/6`、`0/4` 这类粗体数字；分数 ≥ 0.90 视为同一状态。
- `3_2`（手动编队页）接入：ocr1–3 三中三判定界面，`state_6_6` / `state_0_4` 判状态，
  不满足就点 `sp1` 垃圾桶清空，再等状态变为目标值。
- `tests/test_flow_state.py`：字形左右半区判别，以及 expect_states 的“跳过/点击后等待”两条分支。

## [0.19.0] - 2026-12-12

### Added

- **页面信号（signals / gone）**：`flow-run` 支持“同一界面的不同形态”的区分——
  信号命中才点击（如初始编队随机页的「E.G.O刷新 / 刷新随机编队」），没命中就跳过；
  点击后用 `gone` 校验信号消失，确认真的切到目标形态。
- 初始编队步骤 `3_1` 实机验证：随机页（5 中 4 + 信号 2/2）→ 点「手动编队」→
  信号消失；已在手动页时再跑则“无需点击”。
- `tests/test_flow_actions.py` 增加信号解析、跳过/点击两条分支的用例。

## [0.18.0] - 2026-12-12

### Added

- **入口流程（flow-start）**：识别通行证页（`sign_1` + `sign_ocr_1/2` 三中二）→
  解析 `每周经验上限 XX/1000`（容忍 OCR 把 6 读成 G）→ 点返回、10 秒内未回到入口
  再点一次（最多 2 次）→ 回到入口后点“进入”→ 校验入口页消失。
- `--max-weekly-xp` 支持刷满指定经验自动停止；`tests/test_flow_actions.py` 覆盖
  经验解析、回退重试与流程返回码。
- 实机验证：脚本自行完成 入口→通行证（36/1000）→返回→进入→初始编队。

## [0.17.0] - 2026-12-12

### Added

- **流程执行（flow-run）**：按场景内 `rules.json` 的逐步规则执行——识别画面
  （`min_matches` 宽松判定、OCR 文字容错比对）→ 点击指定 ROI → 校验下一步；
  失败每 0.5s 重试、最多 10 次，未命中/未到达时保存现场截图并返回非零。
- 入口步骤实测：识别 `入口+初始/1`（3/4 项）后点击通行证标题，脚本自行到达
  `入口+初始/2`；`tests/test_flow_runner.py` 覆盖规则加载、宽松判定、超时与点击坐标。

## [0.16.0] - 2026-12-12

### Added

- **流程画面识别（flow）**：`schemacraft flow --root shots/流程`，按编号步骤的截图和
  `sign_*`（静态模板）/`sign_ocr_*`（文字条）标注判定“当前在哪个画面”，可选
  `--ocr` 读取文字、`--json` 输出明细、未匹配时 `--save` 存下现场截图。
- `ScreenBook` 支持多尺度模板匹配（0.9–1.1）与同尺寸直配，未知画面返回 None；
  `tests/test_flow_screens.py` 覆盖识别、未知画面与缺失目录。

## [0.15.0] - 2026-12-11

### Added

- 新增脚本侧**基础卡布局库** `data/layouts/<场景>/<布局名>/`：每个布局 = 一个父框 +
  带名字的子框 + 模板，不再依赖某一张截图；`layout export` 从带子框的 ROI 标注里
  整理出 `persona_card` / `ego_card` 两张基础卡（子框已重命名为
  `persona_badge/persona_portrait/persona_name/persona_icons`、
  `ego_tier/ego_name/ego_icons/ego_art`）。
- `layout detect` 对整张奖励截图逐个布局匹配并统计命中数，用组合判定排布；
  `data/layouts/reward/screens.json` 登记排布（已登记 `3p2e`：3 人格 + 2 E.G.O），
  `layout register/screens/list` 维护。
- 新测试 `tests/test_layouts.py` 覆盖布局导出、整屏检测（合成图自匹配）与排布登记。

### Changed

- `roimatch` 的峰值抑制半径保持 0.45 倍模板宽；文档说明「整卡匹配」只适合同一卡框风格，
  换排布时应新增布局而不是放宽阈值。

## [0.14.0] - 2026-12-11


### Added

- ROI 工具**每张图一个工作目录**：`--image` 默认把边车、`templates/`、`parent_boxes.json`、
  `child_boxes.json` 收进 `<图片目录>/<图片名>/`；截图模式存到 `shots/<时间戳>/<时间戳>.png`，
  同名文件不再互相覆盖。
- 「导入父框…」自动发现**同级目录**的 `parent_boxes.json`（`discover_registries` /
  `load_merged_registry`），父框记住来源文件（`source` 字段），连子框一起导入。
- `roimatch` 支持**父框蒙版匹配**：自动挖空子框后做 `TM_CCORR_NORMED + mask`，
  同一排布、不同角色的卡也能命中；新增 `--min-child-score`、`--allow-unknown`。
- 文档补充“每张图一个工作目录”、`shot_latest2.png` 的蒙版匹配实测表。

### Changed

- ROI 工具**默认不再建框即导出模板**（新增「建框即导出模板」开关，默认关）：
  工具只负责记录 ROI 位置，需要模板时手动“导出模板/导出全部”。

## [0.13.3] - 2026-12-11

### Fixed

- 多边形子框（>4 点）闭合后被“吸附到选中框”改写成四边形的问题：改用逐顶点吸附
  `snap_points`，只对 4 点矩形做整框吸附，多边形点数与形状保持不变。
- 画多边形时 `Enter` 偶发不闭合：画布点击会先取得键盘焦点，名称栏的 `Enter`
  在绘制中也会闭合当前多边形。

## [0.13.2] - 2026-12-11

### Added

- ROI 标注支持**拖动已有框**：左键点在框边线上即可移动（父框带动子框），
  松开后自动重导模板、写回 JSON；`Esc` 取消拖动，边线悬停显示移动光标。
- 新增「拖动时吸附对齐（12px）」开关：拖动时边/中线自动吸附到其他框的边/中线。

## [0.13.1] - 2026-12-11

### Added

- ROI 标注支持**自定义命名**：名称可直接输入中英文，空格/标点自动转 `_`（CJK 保留）；
  选中形状后回车或点“重命名”可改名，子框 `parent` 与 `templates/` 下的模板文件同步改名，
  重名自动递增（`card` → `card_1`）。

## [0.13.0] - 2026-12-11

### Changed

- 标注拆成两个索引文件：`parent_boxes.json`（整图父框）与
  `child_boxes.json`（父框下的子框，坐标相对父框）。子框不再混入父框文件。
- 子框按 `(父框名, 名称)` 存储，跨图片共用；新增「导入父框…」对话框，
  可从其他图片导入父框，并可选择是否连同子框、按目标尺寸自动缩放。

## [0.12.0] - 2026-12-11

### Added

- ROI 标注器顶部新增「导入图片…」：可直接载入 PNG/JPG 标注，标注写回
  `<图片>.roi.json`，无需重新截图。
- 新增父框索引 `parent_boxes.json`（schema `schemacraft.parent-boxes/1`）：
  每次保存自动把当前图片的根框（父框）同步进去，子框不写；
  同一文件夹多张图共享一个索引，便于后续跨图复用/匹配。
- `tools/roi_registry.py`、`tests/test_roi_registry.py`。

## [0.11.0] - 2026-12-11

### Added

- ROI 标注升级为「嵌套模板」：父框负责定位、子框负责分类。JSON 的 region 新增
  `parent` 字段；新增 `tools/roi_tree.py`（复制对齐、12px 吸附、父子校验、树遍历）。
- GUI：可拖动矩形框选（更精细的边框/光标定位）、`Ctrl+D` 复制上一个并自动对齐、
  “吸附到选中框”与“新框自动嵌套到选中框”两个开关、树形列表显示父子层级。
- `perception/roimatch.py`：多尺度父模板匹配 + 子模板分类；新增命令
  `schemacraft roimatch --image X --sidecar Y`，输出 `label/box/score`。
- 旧“一个形状一个模板”的用法仍兼容；新逻辑用于奖励页的人格 / E.G.O 卡识别。

### Changed

- 人格 cost：录入 188/197 个；剩余 9 个（10214、10313、10314、10414、10514、
  10705、10908、10912、11016）保留 null，待补。

## [0.10.1] - 2026-12-10

### Fixed

- 截图台默认不再抓到桌面：`--window`/`--class-name` 恢复默认为
  `LimbusCompany` / `UnityWndClass`，没有窗口过滤器时不再挑最大的窗口（那是桌面）。
- 预览状态栏显示真实后端；`desktop` 会标注“桌面兜底，非窗口”，便于发现锁错窗口。

### Added

- 截图台增加窗口下拉框 + “刷新窗口”/“锁定选中”，可手动锁定任意窗口；
  锁定信息存进 `naming_rules.json` 的 `window` 字段，下次自动恢复。
- `--any-window`：跳过标题/类名筛选，按客户区大小选最大窗口。
- 切换文件夹时重新加载该文件夹的 `naming_rules.json`（之前仍用启动时的规则）。

## [0.10.0] - 2026-12-10

### Added

- 截图台 GUI（`schemacraft-shotgui` / `7-截图台.cmd`）：游戏画面预览、选保存文件夹、
  按「前缀 / 后缀 / 位数 / 起始编号」自动编号；`Ctrl+S`/`F12` 保存，`F5` 刷新。
- 每个文件夹的命名规则单独记在该目录的 `naming_rules.json`
  （schema `schemacraft.shot-naming/1`）；保存前扫描同目录同格式文件，
  最大编号 +1 继续，换目录回来也不会撞号。
- `--check`：不弹窗，直接打印“下一张路径 + 编号”，方便脚本/快捷方式自检。
- `schemacraft shotgui` 子命令；`launchers` 增加 7 号启动器与 README 说明。

### Changed

- 快捷方式从 7 个变为 8 个（0–7），`docs/CAPTURE.md` 新增截图台一节。

## [0.9.1] - 2026-12-10

### Added

- 人格 `cost`（0–6，未知为 null）：`run enroll --cost`、`run cost --sinner N --cost C`。
- 替换：对已有人的罪人再次 `enroll` 即替换——保留残片、同步重置为 1、清空旧 E.G.O. 槽位并带新人格基础 zayin E.G.O.。
- 删除：`run drop --sinner N` 清空人格、同步、cost、残片与 E.G.O.。

## [0.9.0] - 2026-12-09

### Added

- `schemacraft run`：一局编队状态文件（默认 `.agent_work/runs/current.json`）。
  - 图式 1–6 的出战/持有上限（5/5、6/7、7/9、8/11、8/12，6 同 5）。
  - 每个罪人的人格、同步 1–4、残片（1→2 需 2、之后各 3，溢出转通用残片）。
  - 每个罪人 4 个 E.G.O. 槽位（名称、稀有度、解析等级 1–5）；编入人格时自动带基础 zayin E.G.O.。
- `docs/RUN-STATE.md`、`tests/test_run_state.py`（10 个用例）。

## [0.8.0] - 2026-12-09

### Added

- `data/roster/`：24 份名单 JSON（12 罪人 × 人格 / E.G.O）。
  - 人格 197 条：id、官方中文名、日文名、稀有度（1/2/3）、S1–S3 罪孽、cost（留空）。
  - E.G.O 117 条：id、官方中文名、日文名、风险等级（zayin/teth/he/waw）。
- `scripts/build_roster.py`：从游戏汉化包、LCWA、wikiwiki 生成名单，不联网。

### Fixed

- 中文名改以游戏汉化包为准：7 个新人格与全部 E.G.O 补齐官方译名
  （`楔子事务所 代表`、`高级定制:: 红派 B2F 线团之巢`、`20611 泪锋之剑` 等）；
  修正 LCWA 与官方不一致的 `黑云会 副组长`（`10811`、`11208`）。

## [0.7.1] - 2026-12-08

### Added

- `docs/WIKI-RESEARCH.md`：2026-12 图式构筑 wiki 调研，含源站可用性、11 月后新增人格、
  E.G.O 名称与解析/同步资源表、编成费用档、E.G.O 推荐与不推荐、卡包/事件数据缺口。
- `data/wiki/`：`identities.json`（200 人格）、`egos.json`（118 E.G.O）、
  `cost_tables.json`（解析/同步资源表）、`identities_s8.json`（S8 带日期子集）。

### Notes

- 卡包概率/内容与全量“人格 ↔ cost”wiki 没有记录，需要实机采集或解包，见文档第 6 节。

## [0.7.0] - 2026-12-08

### Added

- `perception/reward.py`：奖励候选卡 7 槽位（5 人格 + 2 E.G.O.）的坐标与单次整页 OCR 解析，
  输出名称、`残片 +N`、状态行（如“已达编队上限”）与 E.G.O. 分级。
- `tools/windows_ocr.py`：基于系统 `Windows.Media.Ocr`（`zh-Hans`）的离线 OCR，2× 上采样、
  惰性建引擎。
- `data/identities.py`：从 LCWA 的 `assets/templates/dark/share/identity/**/info.json` 读
  人格表（190 条），支持精确/模糊匹配（cutoff 0.72）。
- `schemacraft reward` 命令：截窗口或读截图，输出 7 张候选卡并映射人格 id。
- `docs/REWARD.md`：卡包选择屏、候选卡屏、OCR 方案、LCWA 数据说明与后续计划。

### Changed

- mypy 目标版本改为 3.12（winrt 的类型存根需要 3.12 语法）；winrt 模块跳过 import 检查。

## [0.6.4] - 2026-12-08

### Fixed

- 图标分类改为多比例（0.5/0.62/0.75/0.9）取最高分：精锐、战斗这类“图标几乎填满 splash”
  的格子此前只按 0.62 裁剪，会裁掉一半图标而掉分（实机战斗 0.38 → 0.91）。
- 文档补充：已通过节点不需要按类型补模板（靠菱形环 + clear 印记判定）。

## [0.6.3] - 2026-12-08

### Added

- 蓝节点检测改为“开运算分离 splash”：21×21 椭圆开运算去掉细蓝连线后再找连通域，
  修掉“事件/精锐与连线被当成一个节点”的漏检。
- `perception/fit.py`：`clipped_nodes()` / `vertical_shift()` / `needs_pan()` /
  `visible_nodes()`，判断节点是否越过 `VIEW_TOP=120` / `VIEW_BOTTOM=1160` 安全线。
- `perceive --auto-pan`：节点被 HUD 挡住时竖直平移一次画面并重扫（实机 123px 验证）。

### Fixed

- 相邻两个蓝色 splash 由粗连线相连时只识别出一个节点。

## [0.6.2] - 2026-12-07

### Added

- `perceive --connected-only`：路线记忆只保留与当前位置连通的节点，用于刚进位面时忽略上一图式
  残留的“画框地图板”（旧 `clear` 节点）。

### Fixed

- 暗节点（`DarkNodeDetector`）与蓝色节点的 id 冲突：暗节点 id 现在从现有最大 id+1 开始，
  避免合并边时把蓝色连线接到旧板子的节点上。

## [0.6.1] - 2026-12-07

### Added

- `perception/mapstate.py`：路线记忆。每次扫描按节点投票对齐到已有世界坐标，合并新节点/新连线并
  更新当前位置，旧位置自动降级为已通过；状态存 JSON（含每一步 history），可跨投掷、跨重启累积。
- `schemacraft perceive --state FILE [--reset-state] [--plane N]`：读写路线记忆，并在输出里报告
  “新增 N 节点 / M 连线、当前位置世界坐标”。
- HUD：`hud_roll_0.png`（整枚未掷骰子徽章）作为 `assets/hud/q_badge.png` 兜底，数字字形读不出时
  用多尺度匹配识别“未掷”。
- 启动器 6 号默认带 `--state shots/route_state.json`，每次点一下就累积一帧路线。

### Changed

- `perception/darknodes.py` 的已通过判定改为“菱形环 + `clear` 印记”双门槛（环 ≥0.88、印记 ≥0.50），
  消除了此前的同分假阳性。
- 不同缩放级别的扫描会按格距比例缩放后再合并。

## [0.6.0] - 2026-12-07

### Added

- `perception/darknodes.py`：灰色未到达节点与已通过节点的识别。已通过节点用“菱形边框 + `clear`
  印记”双重校验（环掩膜模板 + 印记模板），灰色节点用 `<state>_<type>.png` 字形模板滑窗，
  颜色只用于判定 `REACHABLE`/`KNOWN`。
- `perceive --dark / --dark-templates`：点状图里同时输出 `[已]` 与灰色节点；`6-识别地图点状图.cmd`
  默认带 `--dark`、`--icons/--dark-templates templates`、`--current-template templates/current.png`。
- 点状图新增已通过标记 `[已]`（ASCII `[x]`）与图例。
- `artifacts/dark_nodes.png`（三种节点状态对照）与 `docs/PERCEPTION.md` 新章节。
- `tests/test_darknodes.py`（7 例：环掩膜、格点校验、颜色判态、印记分数、印记门槛、灰节点字形匹配）。

### Changed

- `IconTemplates`：节点 `icon` 统一存类型值（`battle` 而不是 `blue_battle`）；分类时跳过
  已通过节点（图标不可见）；保留节点原有状态（不再被误改成 `REACHABLE`）。

### Fixed

- 蓝色节点曾被 `gray_*` 模板改名成 `gray_battle` 之类，导致点状图显示 `[?]`。

## [0.5.2] - 2026-12-07

### Fixed

- 剩余投掷为 0 时多一版白色 `0` 模板（`assets/hud/0_white.png`）：红色 0 与白色 0 都会命中，分数从 0.87 提到 1.0。
- 数字模板文件名允许带后缀（如 `0_white.png`）：读取时只取第一个下划线前的部分作为标签，同标签多模板取最高分。

## [0.5.1] - 2026-12-07

**多边形模板真正按形状输出 + HUD 数字识别**。

### Added

* `perception/hud.py`：固定 ROI（骰子 / 剩余投掷）读连通域 + 内置 0–5、`?` 模板，
  阈值 0.80；`HudRead`、`HudReader`、`read_hud`。
* `schemacraft hud` 子命令（截图或窗口，`--json`）；`schemacraft perceive --hud`
  会把读到的骰子/剩余写进点状图标题。
* 数字模板 `perception/assets/hud/{0..5,q}.png`（32×48 灰度），可放自定义目录覆盖。

### Changed

* 模板工具的多边形选区改为按多边形 alpha 保存（只保留围住区域，不再退化成外接框），
  JSON 记录 `shape = {"kind": "polygon", "points": ...}`、`mask_source = "polygon"`；
  多边形模式不再套用“收紧到图标”。
* 启动器 6 号默认带 `--hud`。

### Fixed

* `hud.py` 早期把蓝横幅的 B 通道算进亮度导致剩余投掷读不到，改用 G/R 通道；
  非 2560×1440 时按比例缩放 ROI 与最小连通域阈值。

## [0.5.0] - 2026-12-07

**模板采集升级**：模板工具支持导入截图、三种选区、自定义输出目录、自动/手绘蒙版，
并按“状态 + 类型”统一命名与存放。

### Added

* `tools/template_gui.py`：导入截图（按钮 / `Ctrl+I` / `--image`）、输出文件夹选择、
  正方形（短边为准）/ 长方形 / 多边形三种选区、手绘蒙版（左键保留、右键擦除，
  笔刷 4–48，清空/反相/全部保留）、棋盘格预览、按状态+类型的名称预设。
* `tools/mask_compose.py`：手绘蒙版原语（`blank_mask`/`filled_mask`/`paint_circle`/
  `paint_polygon`/`invert`/`crop`/`compose`），手绘优先于自动蒙版。
* `tools/template_io.save_template(..., alpha=...)`：直接接受手绘 alpha，JSON 记录
  `mask_source: manual`。
* `perception/icons.py`：模板文件名支持 `blue_` / `gray_` 前缀，`IconTemplates(state=...)`
  可只加载某一状态的模板。
* `tests/test_mask_compose.py`、`tests/test_template_gui_modes.py`，以及模板 alpha、
  前缀相关的用例。

### Changed

* 模板预设改为 `blue_<type>` / `gray_<type>` / `current` / `passed`（外加 HUD 预设），
  与感知层的命名约定一致。
* `2-框选模板与蒙版.cmd` 的描述与 `README.txt` 更新。

## [0.4.1] - 2026-12-06

**闪烁感知**：地图图标在约 0.5 s 周期内明暗脉冲，改用线稿模板 + 连拍取帧后，暗相也能稳定分类。

### Added

* `perception/icons.py`：模板改为“线稿 + 紧包围盒 + 96×96 归一化 + 中心化 NCC”；
  加载模板时自动 top-hat 提线，模板与识别两侧同一变换，亮度/背景/缩放不敏感。
* `perception/mapscan.py`：`scan_frames` / `scan_paths` —— 连拍多帧，几何取节点最多的一帧，
  每个节点的类型取该节点分数最高的一帧（图标不是全局同步闪烁）。
* `schemacraft perceive --burst N --interval SEC`：窗口连拍；`6-识别地图点状图.cmd` 默认 `--burst 5`。
* `tests/test_icons.py`、`tests/test_mapscan.py::test_scan_frames_reads_icons_through_the_blink`。

### Changed

* 图标分类阈值 0.5 → 0.45（线稿 NCC 分布不同；实测暗相 0.54–0.71、异类 ≤0.24）。

## [0.4.0] - 2026-12-06

**地图感知层**：从一张游戏截图重建“点状图”，并给出屏幕外节点的缩放 + 拖动拼接方案。

### Added

* `perception/mapscan.py`：扫描 2560×1440 画面 → `DetectedMap`（节点坐标/尺寸/状态/
  类型、横竖连线、格距）。蓝色可达区用 HSV 掩码 + 距离变换找节点；当前提灯用灰度
  多尺度模板匹配；连线沿两节点之间采样蓝像素比例；孤立碎片按尺寸与连边剪枝。
* `perception/icons.py`：按文件名加载图标模板（`battle/elite/event/special/rest/boss`），
  对节点做多尺度 `TM_CCOEFF_NORMED` 分类，阈值 0.5。
* `perception/stitch.py`：跨视野拼接——节点集合两两配对投票求相机位移
  （`Shift`/`estimate_shift`/`merge`/`stitch`），合并时去重、重映射边、保留 CURRENT。
* `render/pointmap.py`：把 `DetectedMap` 画成带图例的点状图（ASCII / 中文 token，
  可选骰子点数与剩余投掷），`render()` 与 `schemacraft perceive` 共用。
* `capture/input.py`：鼠标输入层——`focus/click/drag/wheel`、`pan_delta/pan_view`
  （实测拖拽比例 ≈2.0，快速拖动可达 2.9；拖拽用连续移动事件，单次跳变不触发）。
* CLI `schemacraft perceive`：窗口截图或读图 → 扫描 → 可选多帧 `--frames/--pan-x/`
  `--pan-y` 拼接 → 点状图或 `--json`。
* 快捷方式新增 `6-识别地图点状图.cmd`；`schemacraft launchers` 生成 0~6 号。
* `docs/PERCEPTION.md`：实机事实（骰子徽章显示点数、格距 325/196px、缩放到最小约 9 格、
  拖动比例、背景静态而节点层移动）、算法说明、与 MAA 黑流树海的对比与取舍、限制。
* extras `vision = [opencv-python, numpy, pillow]`；`everything` 包含之。

### Changed

* `capture/__init__.py` 不再声称“不做输入注入”，导出输入层函数。
* `DetectedMap.from_dict`、`IconTemplates`、`Window.grab()` 的接口细节按 mypy strict 收紧。

### Fixed
- 模板保存默认“收紧到图标”（先看选区中心 45% 的线稿，再按 5% 余量裁），修复了
  框得稍大时识别分数从 0.9 掉到 0.2 的问题（`perception/icons.py` 的 `glyph_box`）；
- RGBA 模板读入改为按 alpha 预乘，透明背景不再被当成线稿；
- `template_gui.py` 里重复的 `_auto_seeds`（后定义覆盖了新的 helper）已改名；
- 新增“只保留白色线稿”蒙版模式（`mask_compose.stroke_mask`），`mask_source` 支持 `stroke`。

* 扫描顺序：先定位当前提灯再检测边（否则当前格两侧的蓝边丢失）。
* 格距改用“每个节点最近邻距离的中位数”，避免对角距离把 325 抬到 373。
* 点状图的横线只画在两个 token 之间，不再覆盖 token。

### Known limitations

* 未揭示的暗色节点不可见（游戏本身不画），扫描只能看到已揭示节点。
* 骰子点数 / 剩余投掷次数尚未自动识别，可先用 `--roll/--moves-left` 传入。
* HUD/面板的蓝色元素靠位置过滤，换分辨率或 UI 缩放时需要调整。

## [0.3.0] - 2026-12-06

**双击即用的工具层**：把截图 / 录制 / ROI 从命令行变成“整理好、点一下就用”。

### Added

* `tools/launchers.py` + `schemacraft launchers --dir ...`：生成 `_python.cmd`、
  6 个 `.cmd` 快捷方式（0 检查环境 / 1 整图 ROI / 2 框选模板与蒙版 / 3 开始录制 /
  4 截图 / 5 窗口列表）和 `README.txt`，并建好 `shots/ templates/ recordings/`；
  自动探测解释器、自行设置 `PYTHONPATH`，命令行参数可透传。
* `tools/template_gui.py`（`schemacraft-template`）：框选矩形或多边形 → 点选背景
  种子 → 容差蒙版 → 棋盘格预览 → 导出 `<name>.png` / `.mask.png` / `.json`；
  10 个常用名称预设；`r` 可重新截一张游戏画面。
* `tools/recorder_gui.py`（`schemacraft-record`）：打开即自动选中游戏窗口，可换
  窗口 / 帧率 / 后端 / 连续或即时回放，按钮开始与停止，视频写到
  `recordings/<窗口标题>_<时间戳>.mp4`，带 4 fps 预览。
* `tools/masks.py`：背景蒙版（OpenCV floodFill；缺 OpenCV 时纯 Python BFS），
  默认四角 + 边中点种子，默认容差 18。
* `tools/template_io.py`：模板三件套导出与 `schemacraft.template/1` 元数据
  （box、seeds、容差、文件列表）。
* `tools/naming.py`：窗口标题 → 安全文件名、时间戳命名、重名自动 `-2/-3`。
* `tools/selfcheck.py`：Python / tkinter / Pillow / OpenCV / numpy + 窗口自检。
* `pyproject.toml`：新增 `schemacraft-template`、`schemacraft-record` 两个入口。

### Changed

* `capture/recorder.py`：`record()` 支持 `stop_event` 与 `on_frame`（GUI 后台线程
  停止与预览），参数校验允许“只给停止控件”。
* `capture/windows.py`：`Window` 与 `list_windows` 内部先开启 DPI 感知（此前走 GUI
  路径可能读到 1706×960）；`find_window` 有多个候选时选客户区最大的那个。
* `docs/CAPTURE.md` 新增「双击快捷方式」「录制工具（GUI）」「框选模板 + 蒙版」
  「文件命名」四节；README 与测试数同步。

### Fixed

* `template_gui` 读取 `prefix` 字段时的 `NameError`；空选区导出时报错更明确
  （`template box is empty`）。
* ROI GUI 测试重复创建 Tk root 时偶发 `classicTheme.tcl` 读取失败（测试改为共用
  一个 root + `Toplevel`）。

### Known limitations

* 独占全屏 / DRM 画面可能黑帧，请用无边框窗口；GDI 帧率上限约 30–40 fps。
* 模板匹配感知（P1）还没接上，目前只负责“采模板”。

## [0.2.0] - 2026-12-06

**窗口工具层**：自动脚本的“眼睛”，只针对游戏窗口，不录桌面。

### Added

* `capture/windows.py`：ctypes Win32 窗口枚举（标题/类名/进程/客户区/DPI）、
  `PrintWindow` 抓帧（副屏、遮挡、无焦点均可）与桌面 BitBlt 回退、DPI 感知、
  `WindowNotFound` 友好提示。
* `capture/frame.py`：不可变 `Frame`（裁剪/缩放/规范尺寸/空白检测/保存）、
  `region_from_text`、`iter_frames`、`image_from_file`。
* `capture/png.py`：零依赖 PNG 编码/解码（含 0–4 过滤器的读取），无 Pillow 也能截图。
* `capture/recorder.py`：只录指定窗口；`--duration` 连续录制 MP4（缺 opencv 自动改 PNG 序列），
  `--last N` 环形缓冲“即时回放”，进度回调，内存上限保护。
* `tools/roi.py`：ROI 数据模型（多边形/矩形、64 点上限、模板导出、名称预设与自动编号）、
  `.roi.json` 边车（兼容 LCWA `shapes`）、`templates/` 导出。
* `tools/roi_gui.py`：tkinter 标注器（缩放/平移/撤销/重截/自动保存/自动导出模板），
  `schemacraft-roi` 独立命令与 `schemacraft roi` 子命令。
* CLI：`windows` / `shot` / `record` / `roi` 四个子命令；`shot --strict` 在非 2560×1440 时返回 2。
* `docs/CAPTURE.md`：为什么 N 卡即时回放录不到副屏窗口化游戏、PrintWindow 原理、
  DPI 与 2560×1440、录制参数、ROI 快捷键与 JSON 格式、故障排查。
* 测试：PNG 往返/截断、Frame 几何、ROI 几何与序列化、ROI GUI 冒烟、录制环形缓冲（共 25 个新用例）。

### Changed

* `Frame.save` 优先用 Pillow（快约 20 倍），无 Pillow 时回退自带 PNG 写出。
* `artifacts/` 的 PNG 纳入版本库；`Makefile` 保留 `make check` 作为单一质量门禁。

### Known limitations

* 录制帧率受 GDI PrintWindow 限制（2560×1440 约 39 fps 上限），暂无 WGC 后端；
* 独占全屏下 PrintWindow 可能黑屏，需要窗口化/无边框；
* ROI 模板暂未接模板匹配感知（P1）。

## [0.1.0] - 2026-12-05

首个可运行版本：**寻路内核 + 蒙版模拟器**，不含任何截图/自动化代码。

### Added

* `model/`：不可变 `Graph`（BFS 缓存、最短路径、导出/导入）、`Plane`（起点/休息/boss
  锚点 + 结构校验）、`NodeType`/`NodeState`、`Observation`/`NodeView`（策略视角）。
* `engine.py`：骰子预算、逐轮可达计算、boss 门禁（必经休息）、额外投掷、
  超投扭曲计数、确定性骰序（`roll_sequence`）。
* `generator.py`：随机但合法的位面几何（单调主干 + 死路枝 + 补边），
  约束：唯一 boss 且为叶子、唯一休息且与 boss 相邻、boss 距起点 3~5。
* `policies.py`：`SafePolicy`（deadline + 最大推进，5 投掷内必达）、`GreedyPolicy`、
  `FarmingPolicy`（安全窗口内贪收益）、`BlindPolicy`、`RandomPolicy`。
* `simulator.py`：`FogMode.NONE/TYPES/FULL` 三种蒙版；逐投掷日志、路径、扭曲统计。
* `render/ascii.py`：终端路线图、蒙版回放、路由表、一局汇总表（规范输出）。
* `render/mpl.py`（可选依赖）：同款 PNG（全图、蒙版回放、基准柱状图）。
* `exporter.py` + `cli.py`：JSON 存档/读取，`schemacraft` 命令的
  `map / simulate / bench / demo / validate / export` 子命令。
* `tests/`：108 个用例，含 40 seed × 5 位面 × 5 种骰序的“5 投掷内必达”穷举，
  以及“策略看不到未揭示类型”的 SpyPolicy 断言。
* `docs/RULES.md`、`docs/ARCHITECTURE.md`、`docs/INTEGRATION.md`、`samples/`。

### Known limitations

* 所有规则来自截图观测与官方公告转述，`docs/RULES.md §7` 列出了待实测确认项；
* 尚未实现截图感知与点击执行（`docs/INTEGRATION.md` 给出了接口设计）；
* 特殊节点（骰子/眼睛）只按“可选项”建模，具体效果未知。
