"""机票 / 登机牌信息解析。

机票与登机牌版式众多，且登机牌通常是分栏排版——OCR 出来的文本行
顺序会被打乱，标签与值经常不在同一行。因此这里不依赖“标签 + 值同
行”，而是采用「值特征模式 + 标签存在性」的策略尽力提取：

  · 航班号 / 票号 / 座位：靠值本身的强模式直接匹配；
  · 出发 / 到达：只认已知机场三字码或中文城市名（排除月份缩写等）；
  · 登机时间：支持 HH:MM 与无冒号的 HHMM；
  · 登机口 / 舱位：在票面出现对应标签时，按值的格式（字母+数字 /
    单字母）在全部文本行里挑候选；
  · 乘客：取高频出现的中文姓名（排除地名与票面标签词）。

识别效果与票面版式、清晰度强相关，无法保证每个字段都命中；raw_lines
字段保留全部原始文本，便于人工核对与兜底。
"""
from __future__ import annotations

import re
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional, Tuple

# 航班号：两位航司代码（字母字母 / 字母数字 / 数字字母）+ 3~4 位数字
_FLIGHT = re.compile(r"(?<![A-Z0-9])([A-Z]{2}|[A-Z]\d|\d[A-Z])\s?(\d{3,4})(?![0-9])")
_IATA = re.compile(r"(?<![A-Z])[A-Z]{3}(?![A-Z])")            # 机场三字码
_SEAT_LINE = re.compile(r"\d{1,2}[A-K]")                      # 整行就是座位，如 52A
_SEAT = re.compile(r"(?<![A-Za-z0-9])(\d{1,2}[A-K])(?![A-Za-z0-9])")
_GATE_LINE = re.compile(r"[A-Z]\d{1,2}[A-Z]?")               # 登机口，如 A07 / B12
_TIME = re.compile(r"(?<!\d)([0-2]?\d:[0-5]\d)(?!\d)")
_HHMM = re.compile(r"([01]\d|2[0-3])([0-5]\d)")              # 无冒号时间 1145 -> 11:45
_DATE_CN = re.compile(r"(\d{4})\s*[年./-]\s*(\d{1,2})\s*[月./-]\s*(\d{1,2})")
_DATE_DMON = re.compile(r"(?<![A-Z0-9])(\d{1,2})\s*([A-Z]{3})\s*(\d{2,4})?", re.I)  # 08DEC / 08DEC2024
_TICKET = re.compile(r"\b\d{3}[- ]?\d{10}\b")                 # 电子客票号 13 位

_MONTHS = {m: i + 1 for i, m in enumerate(
    ["JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC"])}

# 航司二字码 → 名称（部分常见，非穷举）
_AIRLINES = {
    "CA": "中国国际航空", "MU": "东方航空", "CZ": "南方航空", "HU": "海南航空",
    "3U": "四川航空", "MF": "厦门航空", "ZH": "深圳航空", "SC": "山东航空",
    "FM": "上海航空", "HO": "吉祥航空", "9C": "春秋航空", "GS": "天津航空",
    "KN": "中国联合航空", "JD": "首都航空", "PN": "西部航空", "EU": "成都航空",
    "GJ": "长龙航空", "NS": "河北航空", "DR": "瑞丽航空", "G5": "华夏航空",
}

# 高频机场三字码 → 城市（非穷举，仅辅助判断起降）
_AIRPORTS = {
    "PEK": "北京", "PKX": "北京大兴", "SHA": "上海虹桥", "PVG": "上海浦东", "CAN": "广州",
    "SZX": "深圳", "CTU": "成都", "TFU": "成都天府", "CKG": "重庆", "HGH": "杭州", "NKG": "南京",
    "XIY": "西安", "WUH": "武汉", "CSX": "长沙", "KMG": "昆明", "XMN": "厦门", "TAO": "青岛",
    "DLC": "大连", "SYX": "三亚", "HAK": "海口", "TSN": "天津", "CGO": "郑州", "SHE": "沈阳",
    "HRB": "哈尔滨", "URC": "乌鲁木齐", "FOC": "福州", "NNG": "南宁", "KWE": "贵阳", "HFE": "合肥",
    "TNA": "济南", "LHW": "兰州", "INC": "银川", "HET": "呼和浩特", "TYN": "太原", "WNZ": "温州",
    "NGB": "宁波", "JJN": "泉州", "HKG": "香港", "MFM": "澳门", "TPE": "台北",
}

# 会被 “3 字母机场码” 正则误命中的词：月份缩写 + 票面常见英文缩写
_IATA_STOP = set(_MONTHS) | {
    "AND", "THE", "FOR", "NOT", "SEA", "ETK", "SEQ", "GTE", "NAME", "ETD", "ETA",
    "DEP", "CNY", "USD", "RMB", "TAX", "FEE", "DOC", "REF", "SVC", "PNR", "SEC",
}

# 常见城市名（覆盖国内票面 “北京 → 上海” 这类不带机场全称的写法）
_CITIES = sorted(
    {
        "北京", "上海", "广州", "深圳", "成都", "重庆", "杭州", "南京", "西安", "武汉",
        "长沙", "昆明", "厦门", "青岛", "大连", "三亚", "海口", "天津", "郑州", "沈阳",
        "哈尔滨", "乌鲁木齐", "福州", "南宁", "贵阳", "合肥", "济南", "兰州", "银川",
        "呼和浩特", "太原", "温州", "宁波", "泉州", "香港", "澳门", "台北", "珠海",
        "桂林", "丽江", "大理", "拉萨", "西宁", "无锡", "南昌", "石家庄", "烟台",
    },
    key=len,
    reverse=True,
)

# 乘客中文名的排除词：票面标签与常见词（避免把 “到达站 / 舱位等级” 等当成姓名）
_NON_NAME = {
    "航班", "姓名", "日期", "座位", "序号", "总价", "常客", "舱位", "等级", "到达",
    "出发", "始发", "登机", "时间", "起飞", "关闭", "停止", "飞行", "关爱", "慈善",
    "公益", "事业", "基金", "中国", "南方", "航空", "东方", "国际", "海南", "安检",
    "信息", "变更", "临时", "目的", "到达站", "舱位等级", "登机口", "登机时间", "卡号",
    "经济舱", "头等舱", "公务舱", "商务舱", "经济", "头等", "公务", "商务",
}


@dataclass
class FlightInfo:
    flight_no: Optional[str] = None
    airline: Optional[str] = None
    date: Optional[str] = None
    passenger: Optional[str] = None
    origin: Optional[str] = None
    destination: Optional[str] = None
    seat: Optional[str] = None
    gate: Optional[str] = None
    boarding_time: Optional[str] = None
    cabin_class: Optional[str] = None
    ticket_no: Optional[str] = None
    raw_lines: List[str] = field(default_factory=list)

    def to_dict(self) -> Dict:
        return asdict(self)


# --------------------------------------------------------------------------- #
# 主解析
# --------------------------------------------------------------------------- #
def parse_flight(lines) -> Dict:
    """解析机票 / 登机牌，lines 可为 TextLine 列表或纯字符串列表。"""
    texts = [t.strip() for t in _to_ordered_texts(lines) if t.strip()]
    info = FlightInfo(raw_lines=texts)
    joined = " ".join(texts)
    upper = joined.upper()

    fm = _FLIGHT.search(upper)
    if fm:
        code, num = fm.group(1), fm.group(2)
        info.flight_no = f"{code}{num}"
        info.airline = _AIRLINES.get(code)

    info.date = _extract_date(joined)
    info.ticket_no = _extract_ticket(joined)
    info.seat = _extract_seat(texts, upper)
    info.passenger = _extract_passenger(texts)
    info.origin, info.destination = _extract_route(texts, upper, joined)
    info.gate = _extract_gate(texts, upper)
    info.boarding_time = _extract_time(texts, joined, upper)
    info.cabin_class = _extract_cabin(texts, joined, upper)
    return info.to_dict()


def _to_ordered_texts(lines) -> List[str]:
    if lines and hasattr(lines[0], "text"):
        from ocr_engine import lines_in_reading_order  # 惰性导入

        return [l.text for l in lines_in_reading_order(lines)]
    return [str(x) for x in lines]


def _extract_date(joined: str) -> Optional[str]:
    dm = _DATE_CN.search(joined)
    if dm:
        return f"{dm.group(1)}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
    dd = _DATE_DMON.search(joined)
    if dd and dd.group(2).upper() in _MONTHS:
        mon = _MONTHS[dd.group(2).upper()]
        day = int(dd.group(1))
        if dd.group(3):
            y = int(dd.group(3))
            y = y + 2000 if y < 100 else y
            return f"{y}-{mon:02d}-{day:02d}"
        return f"{mon:02d}-{day:02d}"
    return None


def _extract_ticket(joined: str) -> Optional[str]:
    m = _TICKET.search(joined)
    return m.group().replace(" ", "").replace("-", "") if m else None


def _extract_seat(texts: List[str], upper: str) -> Optional[str]:
    for t in texts:                       # 优先整行就是座位的（最干净）
        if _SEAT_LINE.fullmatch(t):
            return t
    m = _SEAT.search(upper)
    return m.group(1) if m else None


def _extract_passenger(texts: List[str]) -> Optional[str]:
    """取高频出现的中文姓名（排除地名与标签词）；无则退回拼音。"""
    cands = [
        t for t in texts
        if re.fullmatch(r"[一-龥]{2,4}", t) and t not in _CITIES and t not in _NON_NAME
    ]
    if cands:
        return Counter(cands).most_common(1)[0][0]
    m = re.search(r"\b[A-Z]{2,}/[A-Z]{2,}\b", " ".join(texts))  # 拼音 ZHANG/SAN
    return m.group() if m else None


def _first_city(text: str) -> Optional[str]:
    m = re.search("|".join(map(re.escape, _CITIES)), text)
    return m.group() if m else None


def _extract_route(texts: List[str], upper: str, joined: str) -> Tuple[Optional[str], Optional[str]]:
    """出发 / 到达：只信任已知机场码与中文城市名，避免把月份缩写等当成机场码。

    登机牌常只印目的地（出发地默认为当前机场），此时出发地留空更诚实。
    """
    dest = None
    for t in texts:                       # 1) “到达站 / DESTN / 目的地” 标签 + 中文城市
        if "到达站" in t or "目的" in t or "DESTN" in t.upper():
            city = _first_city(re.sub(r"(到达站|目的地?|DESTN\.?)", "", t, flags=re.I))
            if city:
                dest = city
                break

    pool: List[str] = []                  # 2) 已知机场码 + 中文城市，按出现顺序去重
    for code in _IATA.findall(upper):
        if code in _AIRPORTS and code not in _IATA_STOP and _AIRPORTS[code] not in pool:
            pool.append(_AIRPORTS[code])
    for c in re.findall("|".join(map(re.escape, _CITIES)), joined):
        if c not in pool:
            pool.append(c)

    if len(pool) >= 2:                    # 同时有出发地和到达地
        return pool[0], pool[1]
    if dest is None and pool:             # 只有一个城市，且没识别到“到达站”标签
        dest = pool[0]
    return None, dest


def _extract_gate(texts: List[str], upper: str) -> Optional[str]:
    if not re.search(r"登机口|GATE", upper):
        return None
    for t in texts:                       # 字母+数字，如 A07；排除座位（数字+字母）
        if _GATE_LINE.fullmatch(t) and not _SEAT_LINE.fullmatch(t):
            return t
    m = re.search(r"(?:登机口|GATE)\s*[:：]?\s*([A-Z]?\d{1,3}[A-Z]?)", upper)
    return m.group(1) if m else None


def _extract_time(texts: List[str], joined: str, upper: str) -> Optional[str]:
    m = _TIME.search(joined)              # 优先带冒号 HH:MM
    if m:
        return m.group(1)
    if re.search(r"登机时间|BOARDING", upper):   # 无冒号 HHMM，需有登机时间标签佐证
        for t in texts:
            hm = _HHMM.fullmatch(t)
            if hm:
                return f"{hm.group(1)}:{hm.group(2)}"
    return None


def _extract_cabin(texts: List[str], joined: str, upper: str) -> Optional[str]:
    m = re.search(r"头等舱|公务舱|商务舱|超级经济舱|经济舱", joined)   # 中文舱位词优先
    if m:
        return m.group()
    if re.search(r"舱位|等级|CLASS", upper):     # 否则在有 CLASS 标签时取单字母舱位码
        for t in texts:
            if re.fullmatch(r"[A-Z]", t):
                return t
    return None
