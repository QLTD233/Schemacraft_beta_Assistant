# 贡献指南

感谢你有兴趣改进这个项目！这是一个**纯离线**的寻路内核，改动请保持以下边界。

## 开发环境

```bash
python -m venv .venv
. .venv/Scripts/activate        # Windows
pip install -e ".[dev,plot]"
```

## 提交前必须通过的检查

```bash
ruff check src tests
mypy src
pytest
```

CI（`.github/workflows/ci.yml`）会在 Python 3.11 / 3.12 / 3.13 上执行同样的命令。

## 代码约定

* **核心零依赖**：`model/`、`engine.py`、`generator.py`、`policies.py`、`simulator.py`
  不允许 import 第三方库（`render/mpl.py` 除外，它本来就在可选依赖里）。
* **策略只看 `Observation`**：任何直接读 `Plane` 真值的策略都会破坏“蒙版”这一前提，
  review 时会直接拒绝。
* **确定性**：新增逻辑必须能用固定 seed 复现；测试里禁止依赖系统时间/随机。
* **中文文案**留在 `label_zh`、CLI 输出与文档中；代码标识、注释用英文，
  方便后续与 LCWA 一类项目的英文接口对接。
* 类型注解必须完整（`mypy --strict` 通过）。

## 提 issue 时请附上

* 复现命令（例如 `schemacraft simulate --seed 7 --planes 3 --rolls 1,2,1`）；
* 期望行为与实际行为；
* 如果和视觉识别有关，附一张**脱敏**后的截图或 `Observation.to_dict()` 输出。

## 不要做的事

* 不要提交游戏素材（图标、截图原图）的原始文件，除非已确认可再分发；
  需要示例图时用 `artifacts/` 里的程序生成图；
* 不要加入内存读写、注入、反检测一类功能；
* 不要把 `.agent_work/` 里的个人工作草稿加进版本库。
