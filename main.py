"""命令行入口：识别身份证 / 机票图片并输出结构化信息。

用法示例：
    python main.py 身份证正面.jpg
    python main.py 登机牌.png --type flight
    python main.py id.jpg -o result.json --show-raw
    python main.py ticket.jpg --json > out.json
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

_ID_LABELS = {
    "name": "姓名", "gender": "性别", "nation": "民族", "birth": "出生",
    "address": "住址", "id_number": "身份证号", "id_number_valid": "号码校验",
    "issuing_authority": "签发机关", "valid_period": "有效期限",
}
_FLIGHT_LABELS = {
    "flight_no": "航班号", "airline": "航空公司", "date": "日期", "passenger": "乘客",
    "origin": "出发", "destination": "到达", "seat": "座位", "gate": "登机口",
    "boarding_time": "登机时间", "cabin_class": "舱位", "ticket_no": "票号",
}


def _setup_utf8_stdout() -> None:
    """Windows 终端默认 GBK，可能导致打印中文报错；尽量切到 UTF-8。"""
    try:
        sys.stdout.reconfigure(encoding="utf-8")  # Python 3.7+
    except Exception:
        pass


def detect_type(texts) -> str:
    """根据 OCR 文本特征自动判断是身份证还是机票 / 登机牌。"""
    joined = "".join(texts)
    upper = joined.upper()
    id_hit = sum(k in joined for k in
                 ("公民身份号码", "居民身份证", "签发机关", "出生", "住址", "民族"))
    if re.search(r"\d{17}[\dXx]", joined):
        id_hit += 2  # 18 位身份证号是强特征
    flight_hit = sum(k in joined for k in
                     ("航班", "登机", "舱位", "座位", "始发", "到达", "登机牌", "行程单"))
    flight_hit += sum(k in upper for k in ("FLIGHT", "BOARDING", "GATE", "SEAT", "CLASS"))

    if id_hit == 0 and flight_hit == 0:
        return "id_card"  # 都判断不出时的默认
    return "id_card" if id_hit >= flight_hit else "flight"


def run_ocr(image_path: Path, doc_type: str, lang: str) -> dict:
    """执行 OCR 并解析，返回 {file, type, data}。"""
    from ocr_engine import OCREngine
    from id_card_parser import parse_id_card
    from flight_parser import parse_flight

    engine = OCREngine(lang=lang)
    lines = engine.recognize(image_path)
    texts = [l.text for l in lines]

    if doc_type == "auto":
        doc_type = detect_type(texts)

    data = parse_id_card(lines) if doc_type == "id_card" else parse_flight(lines)
    return {"file": str(image_path), "type": doc_type, "data": data}


def print_pretty(result: dict, show_raw: bool = False) -> None:
    doc_type = result["type"]
    data = result["data"]
    labels = _ID_LABELS if doc_type == "id_card" else _FLIGHT_LABELS
    title = "身份证信息" if doc_type == "id_card" else "机票 / 登机牌信息"

    print(f"\n===== {title} =====")
    for key, zh in labels.items():
        val = data.get(key)
        if key == "id_number_valid":
            val = {True: "通过", False: "未通过", None: "-"}[val]
        if val in (None, ""):
            val = "-"
        print(f"  {zh}：{val}")

    if show_raw:
        print("\n----- 原始 OCR 文本 -----")
        for i, t in enumerate(data.get("raw_lines", []), 1):
            print(f"  {i:>2}. {t}")
    print()


def main(argv=None) -> int:
    _setup_utf8_stdout()
    parser = argparse.ArgumentParser(
        description="身份证 / 机票 OCR 识别（基于 PaddleOCR，本地离线运行）"
    )
    parser.add_argument("image", help="待识别的图片路径")
    parser.add_argument("-t", "--type", choices=["auto", "id_card", "flight"],
                        default="auto", help="证件类型，默认 auto（自动判别）")
    parser.add_argument("-o", "--output", help="将完整结果（含原始文本）保存为 JSON 文件")
    parser.add_argument("--lang", default="ch", help="OCR 语言，默认 ch（中英文）")
    parser.add_argument("--json", action="store_true",
                        help="仅向标准输出打印 JSON（便于管道处理）")
    parser.add_argument("--show-raw", action="store_true", help="额外打印原始 OCR 文本行")
    args = parser.parse_args(argv)

    image_path = Path(args.image)
    if not image_path.exists():
        print(f"错误：找不到文件 {image_path}", file=sys.stderr)
        return 2

    try:
        result = run_ocr(image_path, args.type, args.lang)
    except Exception as e:
        print(f"识别失败：{e}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print_pretty(result, show_raw=args.show_raw)

    if args.output:
        Path(args.output).write_text(
            json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        if not args.json:
            print(f"已保存到：{args.output}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
