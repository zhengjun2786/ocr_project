"""脱机自测：用模拟的 OCR 文本行验证解析逻辑。

不依赖 PaddleOCR，也不需要真实图片，方便在没装模型时快速验证
身份证 / 机票字段解析是否正确。

运行：
    python selftest.py
"""
import sys

try:
    sys.stdout.reconfigure(encoding="utf-8")  # 避免 Windows 终端中文乱码
except Exception:
    pass

from id_card_parser import parse_id_card, validate_id_number
from flight_parser import parse_flight

# 模拟身份证 OCR 文本行（标签与值可能分行 / 同行）
ID_LINES = [
    "姓名", "张三",
    "性别男民族汉",
    "出生1990年5月20日",
    "住址北京市朝阳区某某街道123号院4号楼",
    "公民身份号码110105199005203012",
]

# 模拟登机牌 OCR 文本行
FLIGHT_LINES = [
    "登机牌 BOARDING PASS",
    "航班 CA1234",
    "姓名/NAME ZHANG/SAN",
    "日期 2024年12月8日",
    "北京",
    "上海",
    "座位 23A",
    "登机口 GATE 18",
    "登机时间 BOARDING TIME 14:30",
    "经济舱",
]


def show(title, data):
    print(f"\n===== {title} =====")
    for key, val in data.items():
        if key == "raw_lines":
            continue
        print(f"  {key}: {val}")


if __name__ == "__main__":
    print("身份证号校验码验证:", validate_id_number("110105199005203012"))
    show("身份证解析", parse_id_card(ID_LINES))
    show("机票解析", parse_flight(FLIGHT_LINES))
