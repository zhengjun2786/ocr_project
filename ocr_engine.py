"""PaddleOCR 封装：通用文字识别引擎。

负责加载 PaddleOCR 模型并对图片做文字检测 + 识别，输出统一格式的
文本行（文本、置信度、四角坐标）。对 PaddleOCR 2.x / 3.x 的初始化
参数和返回结构差异做了兼容处理，并支持包含中文 / 空格的图片路径。
"""
from __future__ import annotations

import inspect
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Sequence, Union

import numpy as np

try:
    import cv2
except ImportError as e:  # pragma: no cover
    raise ImportError("缺少 opencv-python，请先安装：pip install opencv-python") from e


@dataclass
class TextLine:
    """单行 OCR 结果。box 为四个角点 [[x, y], ...]。"""

    text: str
    confidence: float
    box: List[List[float]] = field(default_factory=list)

    @property
    def top(self) -> float:
        return min((p[1] for p in self.box), default=0.0)

    @property
    def bottom(self) -> float:
        return max((p[1] for p in self.box), default=0.0)

    @property
    def left(self) -> float:
        return min((p[0] for p in self.box), default=0.0)

    @property
    def center_y(self) -> float:
        return (self.top + self.bottom) / 2


class OCREngine:
    """PaddleOCR 的轻量封装。"""

    def __init__(self, lang: str = "ch", use_angle_cls: bool = True):
        # 若环境同时装了 PyTorch（如 YOLO 环境），必须在 import paddleocr 之前
        # 先 import torch：PaddleOCR 经 albumentations 会间接 import torch，而
        # paddle 先加载会与 torch 的 DLL（OpenMP / MKL）冲突，导致 torch 加载
        # shm.dll 失败（Windows WinError 127）。先让 torch 完成自身 DLL 初始化
        # 即可规避；没装 torch 的纯净环境会自动跳过，无副作用。
        try:
            import torch  # noqa: F401
        except ImportError:
            pass

        try:
            from paddleocr import PaddleOCR
        except ImportError as e:
            raise ImportError(
                "缺少 paddleocr，请先安装：pip install paddlepaddle paddleocr"
            ) from e

        # 不同版本 PaddleOCR 的构造参数名不同：2.x 多用 **kwargs（签名里看不到
        # 具体参数名），3.x 改用 use_textline_orientation。需结合“是否接受
        # **kwargs”判断，否则参数会被静默忽略（例如 use_angle_cls 传不进去）。
        params = inspect.signature(PaddleOCR.__init__).parameters
        accepts_kwargs = any(p.kind == p.VAR_KEYWORD for p in params.values())
        kwargs = {"lang": lang}
        if "use_textline_orientation" in params:  # 3.x 显式参数名
            kwargs["use_textline_orientation"] = use_angle_cls
        elif "use_angle_cls" in params or accepts_kwargs:  # 2.x
            kwargs["use_angle_cls"] = use_angle_cls
        if "show_log" in params or accepts_kwargs:  # 2.x：关闭冗余 DEBUG 日志
            kwargs["show_log"] = False
        self._ocr = PaddleOCR(**kwargs)

    # ---- 公共接口 -------------------------------------------------

    def recognize(self, image: Union[str, Path, np.ndarray]) -> List[TextLine]:
        """识别一张图片，返回文本行列表。"""
        img = self._load_image(image)
        raw = self._run(img)
        return self._normalize(raw)

    # ---- 内部实现 -------------------------------------------------

    def _run(self, img):
        # 优先用 .ocr()；个别版本需要 cls 参数。
        try:
            return self._ocr.ocr(img)
        except TypeError:
            return self._ocr.ocr(img, cls=True)

    @staticmethod
    def _load_image(image) -> np.ndarray:
        if isinstance(image, np.ndarray):
            return image
        path = Path(image)
        if not path.exists():
            raise FileNotFoundError(f"找不到图片文件：{path}")
        # cv2.imread 在 Windows 上无法读取中文路径，改用 imdecode。
        data = np.fromfile(str(path), dtype=np.uint8)
        img = cv2.imdecode(data, cv2.IMREAD_COLOR)
        if img is None:
            raise ValueError(f"无法解码图片（格式不支持或文件损坏）：{path}")
        return img

    @staticmethod
    def _normalize(raw) -> List[TextLine]:
        """把不同版本的返回结构统一成 TextLine 列表。"""
        lines: List[TextLine] = []
        if not raw:
            return lines

        # --- 3.x：list[dict]，含 rec_texts / rec_scores / rec_polys ---
        if isinstance(raw[0], dict):
            for page in raw:
                texts = page.get("rec_texts") or []
                scores = page.get("rec_scores") or []
                polys = page.get("rec_polys")
                if polys is None:
                    polys = page.get("dt_polys") or []
                for i, text in enumerate(texts):
                    score = float(scores[i]) if i < len(scores) else 0.0
                    box = []
                    if i < len(polys) and polys[i] is not None:
                        box = np.asarray(polys[i]).tolist()
                    lines.append(TextLine(str(text), score, box))
            return lines

        # --- 2.x：raw = [page]，page = [[box, (text, score)], ...] ---
        page = raw[0] if (len(raw) == 1 and isinstance(raw[0], list)) else raw
        for item in page:
            if not item:
                continue
            try:
                box = np.asarray(item[0]).tolist()
                text, score = item[1][0], item[1][1]
            except (IndexError, TypeError):
                continue
            lines.append(TextLine(str(text), float(score), box))
        return lines


def lines_in_reading_order(lines: Sequence[TextLine], row_tol: float = 12.0) -> List[TextLine]:
    """按阅读顺序（先上后下、同行从左到右）排序文本行。"""
    return sorted(lines, key=lambda l: (round(l.center_y / row_tol), l.left))


def full_text(lines: Sequence[TextLine], sep: str = "\n") -> str:
    """拼接所有文本行为整段文本（按阅读顺序）。"""
    return sep.join(l.text for l in lines_in_reading_order(lines))
