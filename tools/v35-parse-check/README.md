# V35 解析验证脚本（开发期验证工具）

**这不是正式解析器，也不是完整验收测试。** 这些脚本是 2026-12-04 一次独立检查用的工具，随报告提供，方便复核检查逻辑。对应报告：[docs/validation/V35-parse-check.md](../../docs/validation/V35-parse-check.md)（2026-12-04 版）。

以后开发解析子系统（[ARCHITECTURE.md](../../docs/ARCHITECTURE.md) 第 9 节第 1 步）时，校验逻辑会迁入正式测试套件，届时替换或归档本目录。

## 文件

| 文件 | 作用 |
| --- | --- |
| `run_checks.py` | 入口：按 SHA-256 找到样本 S1、S2，解析、校验、对比，并和报告第 4 节的数值核对 |
| `parse_voyago.py` | 按坐标和字体解析 Voyago 路书（检查用的原脚本，只做了注释和入口调整） |
| `validate.py` | 11 项交叉校验，以及按原文精度计算的距离舍入容差 |
| `compare.py` | 两个版本逐 Run 的去标识化对比 |
| `requirements.txt` | 依赖版本 |
| `test_checks.py` | 无需真实样本的合成回归检查，覆盖解析异常阻断、输出脱敏及未执行状态 |

## 运行

依赖 Python 3 和 pdfplumber 0.11.10：

```sh
python3 -m pip install -r tools/v35-parse-check/requirements.txt
python3 tools/v35-parse-check/run_checks.py --samples /path/to/private-samples
# 或者
SCHOOL_NAV_SAMPLE_DIR=/path/to/private-samples python3 tools/v35-parse-check/run_checks.py
```

样本目录里的 PDF 按 SHA-256 识别，文件名不限，哈希值见报告第 2 节。

退出码：

- `0`：8 个 Run 无未处理解析异常，全部通过，并与报告数值一致。
- `1`：执行了，但有未处理的 Run 解析异常、文档级未识别行、数值校验失败，或与报告不一致。
- `2`：**未执行**。没有指定样本目录、目录不存在、缺少任一样本或缺少依赖时，都会输出“未执行（NOT RUN）”，不会显示通过。

## 数据保护

- 脚本里没有内嵌学生信息、真实地址或样本正文。仓库里也没有样本和解析结果。
- 屏幕输出只有计数、序号和数值，不打印学生姓名、站名、门牌或备注。
- 完整解析结果含学生信息，默认不写盘。确实需要时用 `--dump-dir` 指定仓库外的私有目录；目录在仓库内时脚本拒绝执行。

## 合成回归检查

```sh
python3 -m unittest discover -s tools/v35-parse-check -p 'test_*.py' -v
```

只使用虚构的结构化数据，Python 标准库即可运行。回归检查实际执行校验器及 CLI 汇总逻辑，替代 PDF 提取和私有报告样本，不替代通过或失败判定。它不能证明真实 PDF 提取正确，也不能替代 S1、S2 的重跑。

解析器的 Run `issues` 不再只是打印数量：任意未处理项均阻止通过，校验输出仅携带数量、不携带原文。当前文档级 `warnings` 表示未识别的源行，也阻止整体通过；校验器中的非标准站名提示仍为非阻断提示，不与前者混用。若未来某类异常可忽略，须先增加明确分类及对应测试，不能默认忽略。
