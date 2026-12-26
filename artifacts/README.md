# 生成的图片

这里的 PNG 都是由仓库代码生成的，可以用一条命令重建：

```bash
schemacraft map    --seed 42 --plane 1 --artifacts artifacts
schemacraft demo   --seed 42 --artifacts artifacts --rolls 2,1,1,3
schemacraft bench  --planes 200 --seed 0 --artifacts artifacts
```

| 文件 | 内容 |
| --- | --- |
| `plane_42_1.png` | seed=42 第 1 图式的完整路线图（全知视角） |
| `demo_full.png` | 开局第一帧的蒙版画面（只有起点与首领已知，其余未揭示） |
| `demo_replay.png` | 蒙版回放：每次投掷后策略**实际能看到**的画面（蓝=可前往，紫=已完成，灰=已知，浅灰=未知） |
| `benchmark.png` | 5 种策略在同一批位面上的成功率与平均投掷次数 |

`demo_replay.png` 是理解本项目最直观的一张图：第 1 帧骰子=2，只有 3 个节点变蓝；
到第 3 帧站在休息节点上，boss 才第一次变成可前往。
