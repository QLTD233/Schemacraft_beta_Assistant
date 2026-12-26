# 样例数据

* `run_seed42.json` — `schemacraft export --seed 42 --planes 5` 生成的完整一局存档，
  可以直接用 `schemacraft validate --file samples/run_seed42.json` 校验，
  或用 `schemacraft simulate --seed 42 --planes 5` 复现同样的位面。

## 格式

```jsonc
{
  "schema": 1,
  "name": "generated",
  "seed": 42,
  "rules": {
    "min_roll": 1,
    "max_roll": 3,
    "throws_per_plane": 5,
    "boss_gate_rest": true,
    "allow_revisit": true
  },
  "generator": { "cols": 5, "rows": 5 },   // 可选：生成参数
  "planes": [
    {
      "index": 1,
      "start": 0,
      "boss": 4,
      "rest": 3,
      "seed": 478163327,                  // 该位面独立种子（可复现骰序）
      "graph": {
        "nodes": [
          { "id": 0, "col": 2, "row": 4, "type": "start" },
          { "id": 1, "col": 2, "row": 3, "type": "event" },
          { "id": 2, "col": 3, "row": 3, "type": "elite" },
          { "id": 3, "col": 4, "row": 3, "type": "rest" },
          { "id": 4, "col": 4, "row": 2, "type": "boss" }
        ],
        "edges": [[0, 1], [1, 2], [2, 3], [3, 4]]
      }
    }
  ]
}
```

* `type` 取值：`start` / `battle` / `elite` / `event` / `rest` / `boss` / `special`，
  也可以写 `null`（未知）。
* 位置坐标 `col`、`row` 是格点（row 向下增大），用于渲染；规划只依赖 `edges`。
* 手写或从截图识别出来的平面，只要满足约束（连通、boss 是叶子、休息与 boss 相邻、
  boss 距离 ≥ 3），就能直接喂给 `schemacraft validate` / `simulate` 之外的任何 API：

```python
from schemacraft_assistant import load_planes, Simulator, make_policy

planes = load_planes("samples/run_seed42.json")
outcome = Simulator(make_policy("safe")).run(planes[0])
print(outcome.cleared, outcome.rolls, outcome.distortion)
```
