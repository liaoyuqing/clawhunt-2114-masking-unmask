# 会员空间平台 · 模型输出占位符还原服务（MaskingService.unmask）

本仓库是订单 #2114 的交付工程：实现 `MaskingService.unmask`，把模型输出中的
占位符按请求映射表还原为原始值。纯内存逻辑，不依赖数据库、缓存或任何外部服务。

## 运行前提

- Python 3.11 及以上（已用 3.11.9 实测）
- 仅标准库运行；单元测试需要 pytest 8.x
- 无第三方网络 SDK，无境外数据传输

安装测试依赖：

```bash
python -m pip install pytest
```

## 目录结构

```
app/
  __init__.py
  masking.py          # MaskingService、流式缓冲器、可配置变形规则
tests/
  test_unmask.py      # 非流式还原、变形容错、JSON 还原、restore 开关
  test_stream_buffer.py  # 流式分片边界（跨 2 片/跨 3 片）与残余缓冲
docs/checks/
  pytest.log          # 单元测试原始输出
  demo.log            # 各验收点实测值原始输出
  ac-states.log       # 逐条验收状态对照（AC｜状态项｜期望｜实测｜证据）
  demo.py             # 生成 demo.log 的取证脚本
conftest.py           # 让 app 包可被导入
pytest.ini            # 测试配置
README.md
```

## 运行与验证

在仓库根目录执行：

```bash
python -m pytest -v
```

预期输出末行为 `15 passed`。实测原始日志见 `docs/checks/pytest.log`。

生成逐项实测值：

```bash
python docs/checks/demo.py
```

输出会逐行打印各验收点的期望与实际值，另存于 `docs/checks/demo.log`。

## 功能说明

`MaskingService` 的构造参数：

- `mapping`：请求映射表，形如 `{"PHONE_1": "13800001111"}`，键不区分大小写。
- `rules`：可配置的变形规则列表，默认内置四条（双双方括号、中文方头括号、
  单层方括号、双花括号），可按需增删。
- `restore`：是否执行还原；为 `False` 时原样返回（统计类调用使用）。
- `max_buffer`：流式片尾未闭合片段的缓冲上限，默认 24 个字符。

主要方法：

- `unmask(text)`：非流式，一次替换返回。
- `unmask_json(obj)` / `unmask_json_text(raw)`：只在字符串值内部还原，
  不改动键名、数字、布尔与空值，保证 `json.loads` 仍可解析。
- `stream_unmask(chunks, on_chunk)`：流式还原；通过 `on_chunk` 逐段回调，
  返回累计全文；流结束时把残余缓冲原样输出，绝不丢字。

## 关键行为

1. 流式片尾出现未闭合的双方括号起点时，最多缓冲 24 个字符，拼出完整占位符
   后再输出；超过上限仍不闭合则按普通文本处理。
2. 变形容错：`[[PHONE 1]]`、`【PHONE_1】`、`[PHONE_1]`、`{{PHONE-1}}`
   等写法都能还原为同一原始值。
3. 映射表中不存在的占位符原样保留，并递增一次未知计数（只计数，不记录原值）。
4. `restore=False` 时文本、流式与 JSON 三条路径都保持原样，不做任何替换。

## 验收对照

逐条映射与实测值见 `docs/checks/ac-states.log`；原始证据见
`docs/checks/pytest.log` 与 `docs/checks/demo.log`。

## 对接点

本服务为纯函数式组件，可被模型网关（S5-GW-006 的 on_chunk 钩子）直接调用：
把网关每次产出的分片序列交给 `stream_unmask`，并把 `on_chunk` 设置为网关
向下游推送分片的回调即可。
