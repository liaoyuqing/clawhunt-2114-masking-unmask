import os
import sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))

"""打印各验收点的实测值，供 docs/checks/ac-states.log 取证。"""
import json
from app.masking import MaskingService

mapping = {"PHONE_1": "13800001111", "NAME_2": "虚构示例企业"}

# AC1 跨 2 片
s1 = MaskingService(mapping=mapping)
r1 = s1.stream_unmask(["您好，电话是 [[PHON", "E_1]] ，请回电。"])
print("AC1-2chunk =>", repr(r1))

# AC1 跨 3 片
s2 = MaskingService(mapping=mapping)
r2 = s2.stream_unmask(["您好，电话是 [[PH", "ONE_1]", "] ，请回电。"])
print("AC1-3chunk =>", repr(r2))

# AC2 三种变形
s3 = MaskingService(mapping=mapping)
for raw in ("[[PHONE 1]]", "【PHONE_1】", "[PHONE_1]"):
    print("AC2", raw, "=>", repr(s3.unmask(raw)))

# AC3 JSON
s4 = MaskingService(mapping=mapping)
raw = json.dumps({"phone": "[[PHONE_1]]", "name": "[[NAME_2]]", "level": 3}, ensure_ascii=False)
out = s4.unmask_json_text(raw)
obj = json.loads(out)
print("AC3 raw        =>", raw)
print("AC3 restored   =>", out)
print("AC3 json.loads ok, phone =", obj["phone"], ", name =", obj["name"], ", level =", obj["level"])

# AC4 restore=false
s5 = MaskingService(mapping=mapping, restore=False)
print("AC4 unmask(restore=false) =>", repr(s5.unmask("请联系 [[PHONE_1]] 确认。")))
print("AC4 stream(restore=false) =>", repr(s5.stream_unmask(["统计 [[PHON", "E_1]] 完成"])))

# 附加：未知占位符计数
s6 = MaskingService(mapping=mapping)
s6.unmask("未知 [[PHONE_9]] 保留")
print("EXTRA unknown_placeholder =>", s6.unknown_placeholder)