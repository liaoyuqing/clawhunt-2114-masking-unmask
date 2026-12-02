"""流式分片缓冲的单元测试：重点覆盖占位符跨 2 片、跨 3 片的边界。"""
from app.masking import MaskingService


def _svc(**kw):
    return MaskingService(mapping={"PHONE_1": "13800001111"}, **kw)


# ---- AC1：占位符被拆在 2 个 chunk 中还原正确 ----
def test_ac1_split_across_two_chunks():
    svc = _svc()
    chunks = ["您好，电话是 [[PHON", "E_1]] ，请回电。"]
    emitted = []
    full = svc.stream_unmask(chunks, on_chunk=emitted.append)
    assert full == "您好，电话是 13800001111 ，请回电。"
    # 未闭合的 "[[" 片段必须被缓冲，不能提前吐出半截占位符
    assert not any("[[PHON" in part for part in emitted)


# ---- AC1：占位符被拆在 3 个 chunk 中还原正确 ----
def test_ac1_split_across_three_chunks():
    svc = _svc()
    chunks = ["您好，电话是 [[PH", "ONE_1]", "] ，请回电。"]
    full = svc.stream_unmask(chunks)
    assert full == "您好，电话是 13800001111 ，请回电。"


def test_stream_trailing_single_bracket_buffered():
    # 分片恰好切在单个 "[" 与 "[PHONE_1]]" 之间
    svc = _svc()
    full = svc.stream_unmask(["电话 [", "[PHONE_1]] 谢谢"])
    assert full == "电话 13800001111 谢谢"


def test_stream_flush_residual_raw():
    # 流结束时若有无法闭合的残余 "[[" 缓冲，必须原样输出，不丢字
    svc = _svc()
    full = svc.stream_unmask(["前缀 [[残片", "继续"])
    assert full == "前缀 [[残片继续"


def test_stream_buffer_bound_24():
    # 超过 24 字符仍无 "]]" 时不再缓冲，按普通文本输出
    svc = _svc()
    long_tail = "[[" + "A" * 30
    full = svc.stream_unmask([long_tail])
    assert full == long_tail


# ---- AC4：流式 restore=false 时保持占位符不变 ----
def test_ac4_stream_restore_false():
    svc = _svc(restore=False)
    chunks = ["统计 [[PHON", "E_1]] 完成"]
    full = svc.stream_unmask(chunks)
    assert full == "统计 [[PHONE_1]] 完成"
