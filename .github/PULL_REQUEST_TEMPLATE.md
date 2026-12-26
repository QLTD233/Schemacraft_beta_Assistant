## 改动内容

<!-- 一句话说明这个 PR 做了什么 -->

## 检查清单

- [ ] `ruff check src tests` 通过
- [ ] `mypy src` 通过
- [ ] `pytest` 通过
- [ ] 策略仍然只读 `Observation`，没有直接访问 `Plane` 真值
- [ ] 如果改了规则假设，同步更新了 `docs/RULES.md`
- [ ] 没有提交游戏原始素材或个人工作目录（`.agent_work/`）
