"""MaskingService —— 模型输出占位符还原（unmask）实现。

本模块是纯内存逻辑：不依赖数据库、缓存或任何外部服务，仅使用标准库。
它把模型输出（非流式文本 / 流式分片 / 结构化 JSON）中的占位符按请求映射表
还原为原值，并容忍模型对占位符的常见改写。

设计要点
--------
1. 非流式：一次性在整段文本上按变形规则做替换。
2. 流式：通过 on_chunk 钩子逐片处理；当片尾出现未闭合的 "[[" 时，最多缓冲
   MAX_BUFFER (24) 个字符，等拼出完整占位符再输出；流结束 flush() 把残余缓冲
   原样吐出，保证不丢字。
3. 容错：占位符可能被模型写成 [[PHONE 1]]、【PHONE_1】、[PHONE_1]、{{PHONE-1}}
   等形态；规则以可配置列表 DEFORMATION_RULES 描述，按顺序尝试。
4. 未知占位符（不在映射表内）原样保留，并递增 unknown_placeholder 计数；
   计数不记录原值，避免日志泄漏敏感值。
5. 结构化 JSON：只在字符串值内部还原，不改动键名、数字、布尔、null，保证
   json.loads 仍可解析。
6. restore=False：直接原样返回，不做任何还原（统计类调用使用）。
"""
from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass, field
from typing import Callable, Dict, Iterable, List, Optional, Tuple

logger = logging.getLogger(__name__)

# 流式场景下，片尾 "[[..." 未闭合时最多缓冲的字符数。
MAX_BUFFER = 24

# 可配置的变形规则列表：(规则名, 正则, 说明)。
# 每条正则都用命名组 name / index 捕获占位符的逻辑名与序号，
# 拼成规范键 "NAME" 或 "NAME_INDEX"（大写、空格/连字符统一成下划线）。
_DEF_RULES: List[Tuple[str, str]] = [
    # 标准双双方括号：[[PHONE 1]] / [[PHONE_1]] / [[PHONE-1]]
    ("double_bracket", r"\[\[\s*([A-Za-z][A-Za-z0-9]*)\s*[_\s-]?\s*(\d+)?\s*\]\]"),
    # 中文书名号/方头括号：[[PHONE_1]] 或  【PHONE_1】
    ("lenticular", r"【\s*([A-Za-z][A-Za-z0-9]*)\s*[_\s-]?\s*(\d+)?\s*】"),
    # 单层方括号：[PHONE_1] / [PHONE 1]
    ("single_bracket", r"(?<!\[)\[\s*([A-Za-z][A-Za-z0-9]*)\s*[_\s-]?\s*(\d+)?\s*\](?!\])"),
    # 双花括号：{{PHONE-1}} / {{PHONE_1}}
    ("double_brace", r"\{\{\s*([A-Za-z][A-Za-z0-9]*)\s*[_\s-]?\s*(\d+)?\s*\}\}"),
]


def _norm_key(name: str, index: Optional[str]) -> str:
    """把捕获到的名字与序号拼成映射表使用的规范键。"""
    base = re.sub(r"[\s-]+", "_", name.strip()).upper()
    if index:
        return base + "_" + str(index)
    return base


@dataclass
class MaskingService:
    """占位符还原服务。

    参数
    ----
    mapping: 请求映射表，键是占位符名（如 "PHONE_1"），值是原始敏感值。
    rules: 可配置变形规则列表，默认 _DEF_RULES。
    restore: 是否执行还原；False 时原样返回。
    max_buffer: 流式缓冲上限，默认 24。
    """

    mapping: Dict[str, str] = field(default_factory=dict)
    rules: List[Tuple[str, str]] = field(default_factory=lambda: list(_DEF_RULES))
    restore: bool = True
    max_buffer: int = MAX_BUFFER
    unknown_count: int = 0  # 未知占位符计数（只计数，不记原值）

    # 预编译规则：[(name, compiled_regex)]
    _compiled: List[Tuple[str, "re.Pattern[str]"]] = field(init=False, repr=False, default_factory=list)

    def __post_init__(self) -> None:
        # 统一映射表键为大写，容忍大小写差异。
        self.mapping = {str(k).upper(): v for k, v in dict(self.mapping or {}).items()}
        self._compiled = [(n, re.compile(p)) for n, p in self.rules]

    # ------------------------------------------------------------------
    # 非流式还原
    # ------------------------------------------------------------------
    def _substitute(self, text: str) -> str:
        if not self.restore or not text:
            return text

        def _one(match: "re.Match[str]", mapping: Dict[str, str]) -> str:
            key = _norm_key(match.group(1), match.group(2))
            if key in mapping:
                return str(mapping[key])
            # 未知占位符：原样保留，只计数一次（不记录原值）。
            self.unknown_count += 1
            logger.info("unknown_placeholder count=%d", self.unknown_count)
            return match.group(0)

        out = text
        # 依次应用每条变形规则；先长后短避免重复命中。
        for _name, rx in self._compiled:
            out = rx.sub(lambda m: _one(m, self.mapping), out)
        return out

    def unmask(self, text: str) -> str:
        """非流式：直接替换返回。restore=False 时原样返回。"""
        if not self.restore:
            return text
        return self._substitute(text)

    # ------------------------------------------------------------------
    # 结构化 JSON 还原（只改字符串值）
    # ------------------------------------------------------------------
    def unmask_json(self, data):
        """递归还原 JSON 结构中的字符串值，不破坏结构。

        仅对 str 调用 unmask；dict 的键、数字、布尔、None 保持不变。
        """
        if not self.restore:
            return data
        if isinstance(data, str):
            return self.unmask(data)
        if isinstance(data, list):
            return [self.unmask_json(x) for x in data]
        if isinstance(data, dict):
            return {k: self.unmask_json(v) for k, v in data.items()}
        return data

    def unmask_json_text(self, raw: str) -> str:
        """接收 JSON 文本，解析→还原字符串值→重新序列化。"""
        if not self.restore:
            return raw
        obj = json.loads(raw)
        obj = self.unmask_json(obj)
        return json.dumps(obj, ensure_ascii=False)

    # ------------------------------------------------------------------
    # 流式还原
    # ------------------------------------------------------------------
    def stream_unmask(self, chunks: Iterable[str], on_chunk: Optional[Callable[[str], None]] = None) -> str:
        """流式还原。

        chunks: 模型输出的分片序列（每片是 str）。
        on_chunk: 每得到一段可安全输出的文本就回调一次；返回累计输出的全文。

        行为：
        - 缓冲区累积待判定文本；
        - 若缓冲区末尾出现未闭合的 "[["，且从 "[[" 起到末尾不足 max_buffer，
          则继续等待更多分片；
        - 否则对缓冲区可安全部分做还原并输出，保留片尾未闭合片段。
        - 迭代结束调用 flush()，把残余缓冲原样输出。
        """
        emitted: List[str] = []

        def _emit(s: str) -> None:
            if not s:
                return
            emitted.append(s)
            if on_chunk is not None:
                on_chunk(s)

        buffer = ""
        for chunk in chunks:
            if chunk is None:
                continue
            buffer += chunk
            # 反复尝试从缓冲区取出可安全输出的前缀
            while True:
                safe, rest = self._split_safe(buffer)
                if not safe:
                    break
                _emit(self.unmask(safe))
                buffer = rest
        # 流结束：残余缓冲原样输出（不还原，保证不丢字）
        if buffer:
            _emit(buffer)
            buffer = ""
        return "".join(emitted)

    def _split_safe(self, buffer: str) -> Tuple[str, str]:
        """把缓冲区拆成（可安全输出的前缀, 需保留的尾部）。

        规则：
        - 找到最后一个 "[["；若其后的片段已含 "]]"，说明占位符已闭合，可整段输出；
        - 若未闭合且该片段长度 <= max_buffer，则整体保留等待后续分片，
          前面部分可安全输出；超过 max_buffer 视为普通文本，整段输出；
        - 若缓冲区以单个 "[" 结尾（可能是下一个 "[[" 的前半），保留该字符。
        """
        idx = buffer.rfind("[[")
        if idx != -1:
            tail = buffer[idx:]
            if "]]" in tail:
                return buffer, ""
            if len(tail) <= self.max_buffer:
                return buffer[:idx], tail
            # 超过缓冲上限仍未见闭合，视为普通文本
            return buffer, ""
        # 没有未闭合的双括号起点；保留片尾单个 "[" 以拼接跨片占位符
        if buffer.endswith("["):
            return buffer[:-1], "["
        return buffer, ""

    def flush(self, buffer: str) -> str:
        """显式 flush：残余缓冲原样返回（供外部手动驱动时使用）。"""
        return buffer

    # ------------------------------------------------------------------
    # 便捷入口
    # ------------------------------------------------------------------
    def run(self, text: str, stream: bool = False, on_chunk: Optional[Callable[[str], None]] = None) -> str:
        """统一入口：stream=True 走流式（单分片），否则非流式。"""
        if not self.restore:
            if stream and on_chunk is not None:
                on_chunk(text)
            return text
        if stream:
            return self.stream_unmask([text], on_chunk=on_chunk)
        return self.unmask(text)