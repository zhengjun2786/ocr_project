"""身份证信息解析。

从 OCR 文本行中提取结构化字段：姓名、性别、民族、出生、住址、
公民身份号码，以及背面的签发机关、有效期限。

身份证号是最可靠的锚点：匹配到后会做校验码验证，并据此反推出生
日期与性别，用于在对应字段缺失时兜底（号码反推通常比直接 OCR 更准）。
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

# 18 位（末位可能为 X）/ 15 位（老身份证）号码
_ID18 = re.compile(r"\d{17}[\dXx]")
_ID15 = re.compile(r"(?<!\d)\d{15}(?!\d)")
_DATE = re.compile(r"(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})")

# 常见民族（按长度降序匹配，避免 “维” 先于 “维吾尔” 命中）
_NATIONS = sorted(
    [
        "汉", "壮", "满", "回", "苗", "彝", "土家", "藏", "蒙古", "维吾尔",
        "布依", "侗", "瑶", "朝鲜", "白", "哈尼", "哈萨克", "黎", "傣", "畲",
        "傈僳", "仡佬", "东乡", "高山", "拉祜", "水", "佤", "纳西", "羌", "土",
        "仫佬", "锡伯", "柯尔克孜", "达斡尔", "景颇", "毛南", "撒拉", "布朗",
        "塔吉克", "阿昌", "普米", "鄂温克", "怒", "京", "基诺", "德昂", "保安",
        "俄罗斯", "裕固", "乌孜别克", "门巴", "鄂伦春", "独龙", "塔塔尔",
        "赫哲", "珞巴",
    ],
    key=len,
    reverse=True,
)

# 所有标签词，用于地址续行合并时判断 “是否到了下一个字段”
_LABELS = ["姓名", "性别", "民族", "出生", "住址", "公民身份号码",
           "签发机关", "有效期限"]


@dataclass
class IDCardInfo:
    name: Optional[str] = None
    gender: Optional[str] = None
    nation: Optional[str] = None
    birth: Optional[str] = None
    address: Optional[str] = None
    id_number: Optional[str] = None
    id_number_valid: Optional[bool] = None
    issuing_authority: Optional[str] = None  # 背面：签发机关
    valid_period: Optional[str] = None       # 背面：有效期限
    raw_lines: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return asdict(self)


# --------------------------------------------------------------------------- #
# 工具函数
# --------------------------------------------------------------------------- #
def _clean(text: str) -> str:
    """去掉中英文空格等空白字符。"""
    return re.sub(r"\s+", "", text or "").strip()


def _after_label(text: str, labels) -> Optional[str]:
    """若 text 含某标签，返回标签之后的内容（去掉前导冒号 / 空格）。"""
    for lab in labels:
        idx = text.find(lab)
        if idx != -1:
            return text[idx + len(lab):].strip("：:　 ")
    return None


def _clean_name(value: Optional[str]) -> Optional[str]:
    """只保留汉字与间隔点（少数民族姓名含 ·）。"""
    if not value:
        return None
    name = re.sub(r"[^一-龥·]", "", value)
    return name or None


def validate_id_number(num: str) -> bool:
    """校验 18 位身份证号的校验码（GB 11643）。"""
    num = (num or "").strip()
    if not re.fullmatch(r"\d{17}[\dXx]", num):
        return False
    weights = [7, 9, 10, 5, 8, 4, 2, 1, 6, 3, 7, 9, 10, 5, 8, 4, 2]
    checks = "10X98765432"
    total = sum(int(num[i]) * weights[i] for i in range(17))
    return checks[total % 11] == num[17].upper()


def _from_id_number(num: str):
    """从 18 位身份证号反推 (出生 'YYYY年M月D日', 性别)。"""
    birth = f"{num[6:10]}年{int(num[10:12])}月{int(num[12:14])}日"
    gender = "男" if int(num[16]) % 2 == 1 else "女"
    return birth, gender


# --------------------------------------------------------------------------- #
# 主解析
# --------------------------------------------------------------------------- #
def parse_id_card(lines) -> Dict:
    """解析身份证，lines 可为 TextLine 列表或纯字符串列表。返回字段字典。"""
    texts = _to_ordered_texts(lines)
    clean = [_clean(t) for t in texts]
    info = IDCardInfo(raw_lines=[t for t in texts if t.strip()])
    joined = "".join(clean)

    # 1) 身份证号（最强锚点），并据此反推出生与性别
    m = _ID18.search(joined)
    if m:
        num = m.group().upper()
        info.id_number = num
        info.id_number_valid = validate_id_number(num)
        info.birth, info.gender = _from_id_number(num)
    else:
        m15 = _ID15.search(joined)
        if m15:
            info.id_number = m15.group()
            info.id_number_valid = False  # 15 位老号码无校验位

    # 2) 逐行解析标签字段
    n = len(clean)
    for i, line in enumerate(clean):
        if not line:
            continue

        # 姓名
        if info.name is None and "姓名" in line:
            val = _after_label(line, ["姓名"])
            if val:
                info.name = _clean_name(val)
            elif i + 1 < n and clean[i + 1] and not _has_label(clean[i + 1]):
                info.name = _clean_name(clean[i + 1])

        # 性别（若已由号码反推则不覆盖）
        if info.gender is None and "性别" in line:
            gm = re.search(r"性别([男女])", line)
            if gm:
                info.gender = gm.group(1)

        # 民族（OCR 常把 “民族” 认残为 “民” 或与值粘连，故做容错）
        if info.nation is None and "公民" not in line:
            seg = None
            if "民族" in line:
                seg = _after_label(line, ["民族"]) or line
            elif re.match(r"^民族?", line) and len(line) <= 5:
                seg = re.sub(r"^民族?", "", line)
            if seg:
                for nat in _NATIONS:
                    if nat in seg:
                        info.nation = nat
                        break

        # 出生（若已由号码反推则不覆盖）
        if info.birth is None and "出生" in line:
            dm = _DATE.search(line)
            if dm:
                info.birth = f"{dm.group(1)}年{int(dm.group(2))}月{int(dm.group(3))}日"

        # 住址（含续行合并）
        if info.address is None and "住址" in line:
            info.address = _collect_address(clean, i, n)

        # 背面：签发机关
        if info.issuing_authority is None and "签发机关" in line:
            val = _after_label(line, ["签发机关"])
            if not val and i + 1 < n:
                val = clean[i + 1]
            info.issuing_authority = val or None

        # 背面：有效期限
        if info.valid_period is None and "有效期限" in line:
            pm = re.search(
                r"(\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2})\s*[-—~至]+\s*"
                r"(\d{4}[.\-/]\d{1,2}[.\-/]\d{1,2}|长期)",
                line,
            )
            info.valid_period = (
                f"{pm.group(1)}-{pm.group(2)}" if pm else (_after_label(line, ["有效期限"]) or None)
            )

    # 3) 姓名兜底：找一个 2~4 字、不含标签 / 数字的纯中文串
    if info.name is None:
        for t in clean:
            if (
                2 <= len(t) <= 4
                and re.fullmatch(r"[一-龥·]+", t)
                and not _has_label(t)
                and t not in _NATIONS
                and t not in ("男", "女")
            ):
                info.name = t
                break

    return info.to_dict()


def _to_ordered_texts(lines) -> List[str]:
    """把输入统一为按阅读顺序排列的字符串列表。"""
    if lines and hasattr(lines[0], "text"):
        from ocr_engine import lines_in_reading_order  # 惰性导入，避免硬依赖

        return [l.text for l in lines_in_reading_order(lines)]
    return [str(x) for x in lines]


def _has_label(text: str) -> bool:
    return any(lab in text for lab in _LABELS)


def _collect_address(clean: List[str], i: int, n: int) -> Optional[str]:
    """从住址标签行开始，向后合并续行（最多 3 行），遇标签 / 号码即停。"""
    others = [lab for lab in _LABELS if lab != "住址"]
    parts = []
    head = _after_label(clean[i], ["住址"])
    if head:
        parts.append(head)
    j = i + 1
    while j < n and len(parts) < 4:
        nxt = clean[j]
        if not nxt:
            j += 1
            continue
        if any(lab in nxt for lab in others) or _ID18.search(nxt) or _ID15.search(nxt):
            break
        parts.append(nxt)
        j += 1
    return "".join(parts) or None
