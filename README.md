# 身份证 / 机票 OCR 识别

基于 [PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR) 的**本地、离线**身份证与机票 / 登机牌信息识别脚本。敏感信息全程在本地处理，不上传云端（仅首次需联网下载模型）。

## ✨ 特性

- **本地离线**：除首次下载模型外无需联网，适合处理身份证等敏感信息
- **身份证**：姓名、性别、民族、出生、住址、身份证号（含**校验码验证**），并自动从号码反推出生日期与性别做兜底
- **机票 / 登机牌**：航班号、航空公司、日期、乘客、出发 / 到达、座位、登机口、登机时间、舱位、票号
- **自动判别**证件类型（身份证 or 机票）
- 结构化 **JSON** 输出，可保存文件或走管道

## 📦 安装

```bash
pip install -r requirements.txt
```

首次运行 PaddleOCR 会自动下载检测 / 识别 / 方向分类模型（约几十 MB），需联网一次，之后即可完全离线使用。

> 环境：Python 3.8+；默认安装 CPU 版 paddlepaddle。如需 GPU 加速，请参考 PaddlePaddle 官网安装对应的 `paddlepaddle-gpu`。

## 🚀 使用

```bash
# 自动判别类型
python main.py 身份证正面.jpg

# 指定类型
python main.py 登机牌.png --type flight

# 保存完整结果到 JSON，并打印原始 OCR 文本
python main.py id.jpg -o result.json --show-raw

# 仅输出 JSON（便于脚本 / 管道处理）
python main.py ticket.jpg --json > out.json
```

### 参数

| 参数 | 说明 |
| --- | --- |
| `image` | 待识别的图片路径（必填） |
| `-t, --type` | `auto`（默认） / `id_card` / `flight` |
| `-o, --output` | 将完整结果（含原始文本）保存为 JSON 文件 |
| `--lang` | OCR 语言，默认 `ch`（中英文） |
| `--json` | 仅向标准输出打印 JSON |
| `--show-raw` | 额外打印原始 OCR 文本行（便于核对） |

## 🗂 目录结构

```
OCR_project/
├── requirements.txt      # 依赖
├── ocr_engine.py         # PaddleOCR 封装（通用文字识别，输出统一文本行）
├── id_card_parser.py     # 身份证字段解析（含身份证号校验）
├── flight_parser.py      # 机票 / 登机牌字段解析
├── main.py               # 命令行入口（自动判别 + 解析 + 输出）
└── README.md
```

## 🧩 作为库调用

```python
from ocr_engine import OCREngine
from id_card_parser import parse_id_card
from flight_parser import parse_flight

engine = OCREngine(lang="ch")          # 模型只需加载一次，可重复识别多张
lines = engine.recognize("id.jpg")     # -> List[TextLine]（text / confidence / box）

print(parse_id_card(lines))            # 身份证字段字典
# print(parse_flight(lines))           # 机票字段字典
```

`parse_*` 也接受纯字符串列表（`["第一行", "第二行", ...]`），方便脱离 OCR 单独测试解析逻辑。

## 📋 输出字段

**身份证** `name / gender / nation / birth / address / id_number / id_number_valid / issuing_authority / valid_period`

**机票** `flight_no / airline / date / passenger / origin / destination / seat / gate / boarding_time / cabin_class / ticket_no`

两者都附带 `raw_lines`（全部原始 OCR 文本行）作为兜底。

## ⚠️ 注意事项与局限

- 识别准确率取决于图片**清晰度、拍摄角度、光照**；建议正对、无反光、完整入框。
- **机票 / 登机牌版式极其多样**，没有统一模板，字段提取是“尽力而为”：能命中则填，命中不了的字段为 `null`。请务必结合 `raw_lines` 人工核对关键信息。
- 身份证号会做**校验码验证**，`id_number_valid=false` 通常意味着 OCR 把某位数字认错了，可结合原图复核。
- 身份证背面（签发机关 / 有效期限）与正面一般是两张图，需分别识别。
- 本工具仅用于**合法合规**场景（如本人证件录入、授权范围内的业务处理），请勿用于侵犯他人隐私或任何违法用途。
