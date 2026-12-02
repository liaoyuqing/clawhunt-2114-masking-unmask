"""非流式还原、变形容错、JSON 还原、restore 开关的单元测试。"""
import json

from app.masking import MaskingService


def _svc(**kw):
    base = {"PHONE_1": "13800001111", "NAME_2": "虚构示例企业"}
    base.update(kw.pop("mapping", {}))
    return MaskingService(mapping=base, **kw)


def test_unmask_plain_single_placeholder():
    svc = _svc()
    assert svc.unmask("请联系 [[PHONE_1]] 确认。") == "请联系 13800001111 确认。"


def test_unmask_multiple_placeholders():
    svc = _svc()
    out = svc.unmask("[[NAME_2]] 的联系人是 [[PHONE_1]]")
    assert out == "虚构示例企业 的联系人是 13800001111"


# ---- AC2：3 种变形写法均能还原为原值 ----
def test_ac2_deformation_forms():
    svc = _svc()
    # 变形一：双双方括号 + 空格
    assert svc.unmask("甲 [[PHONE 1]]") == "甲 13800001111"
    # 变形二：中文方头括号 + 下划线
    assert svc.unmask("乙 【PHONE_1】") == "乙 13800001111"
    # 变形三：单层方括号 + 下划线
    assert svc.unmask("丙 [PHONE_1]") == "丙 13800001111"


def test_ac2_deformation_forms_each_counted():
    # 单独核验三种形态各自都能命中映射（分别断言，互不依赖）
    mapping = {"PHONE_1": "13800001111"}
    for raw in ("[[PHONE 1]]", "【PHONE_1】", "[PHONE_1]", "{{PHONE-1}}"):
        svc = MaskingService(mapping=mapping)
        assert svc.unmask(raw) == "13800001111", raw


def test_unknown_placeholder_kept_and_counted():
    svc = _svc()
    out = svc.unmask("未知 [[PHONE_9]] 保留")
    assert "[[PHONE_9]]" in out
    assert svc.unknown_placeholder == 1


def test_restore_false_keeps_placeholder():
    svc = _svc(restore=False)
    raw = "请联系 [[PHONE_1]] 确认。"
    assert svc.unmask(raw) == raw
    assert svc.unknown_placeholder == 0


# ---- AC3：JSON 输出还原后仍可 json.loads 且字段值正确 ----
def test_ac3_json_string_values_restored():
    svc = _svc()
    raw = json.dumps(
        {
            "id": 1024,
            "ok": True,
            "note": None,
            "name": "[[NAME_2]]",
            "contact": {"phone": "[[PHONE_1]]", "level": 3},
            "tags": ["[[PHONE_1]]", "plain"],
        },
        ensure_ascii=False,
    )
    restored_text = svc.unmask_json_text(raw)
    obj = json.loads(restored_text)  # 必须仍可解析
    assert obj["id"] == 1024
    assert obj["ok"] is True
    assert obj["note"] is None
    assert obj["name"] == "虚构示例企业"
    assert obj["contact"]["phone"] == "13800001111"
    assert obj["contact"]["level"] == 3
    assert obj["tags"][0] == "13800001111"
    assert obj["tags"][1] == "plain"


def test_ac3_json_keys_not_touched():
    # 键名即使形似占位符也不能被替换
    svc = _svc()
    raw = json.dumps({"[[PHONE_1]]": "value"}, ensure_ascii=False)
    obj = json.loads(svc.unmask_json_text(raw))
    assert "[[PHONE_1]]" in obj
    assert obj["[[PHONE_1]]"] == "value"


def test_ac4_restore_false_json_keeps_placeholder():
    svc = _svc(restore=False)
    raw = json.dumps({"phone": "[[PHONE_1]]"}, ensure_ascii=False)
    out = svc.unmask_json_text(raw)
    assert out == raw
    assert json.loads(out)["phone"] == "[[PHONE_1]]"
