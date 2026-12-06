# 首次配置本机文献检索环境

`paper-literature` 随包提供只读 Zotero 和本地 PaperQA2 适配器。项目文献和知识卡保存在项目自己的资料目录，逐页缓存位于本次任务的私有缓存目录。安装 Python 包后，可以先运行 `paper-literature engine-status` 看实际准备状态。

日常读取已整理的项目知识可直接运行 `paper-literature recall --question "<本轮问题>"`。需要回到选定全文做原页检索时，才使用下述 PaperQA2 环境。[项目知识入门](LITERATURE_QUICKSTART.md)

## 在 Linux 或 WSL 配置一次

当前完整依赖锁在 Linux、CPython 3.12 验证。以下步骤由本机 Codex 按实际环境执行。Windows 使用自己的 WSL 运行同一环境，Zotero 桌面版仍可在 Windows 上打开。已有可用环境时沿用其实际路径。

```sh
paper-literature engine-setup
paper-literature engine-status
```

`engine-setup` 检查现有环境，按随包完整依赖锁准备独立环境，再获取并校验公开分词器。网络下载在这个明确的安装入口执行，后续查询只使用选定的本地全文。安装目录、离线 wheel 目录等可配置项以 `engine-setup --help` 为准。

需要手动恢复时可以采用下面的同等步骤，路径由 Codex 填入实际已安装的包位置。

```sh
PQA_ENV="$HOME/.local/share/venvs/literature-research-paperqa-2026.8.12"
TOKENIZERS="$HOME/.cache/webPaperWriting/paperqa-2026.8.12/tokenizers"
python3.12 -m venv "$PQA_ENV"
"$PQA_ENV/bin/python" -m pip install -r /absolute/installed-package/paper_studio/references/engines/requirements-paperqa-2026.8.12-linux-py312.txt
"$PQA_ENV/bin/python" -m pip check
```

完整锁包含本适配器实际验证的 `paper-qa==2026.8.12`、`paper-qa-pypdf==2026.8.12`、`pypdf==6.21.4` 和其依赖。平台或 Python 版本改变时，单独验证安装及原页检索。首次安装从官方 PyPI 获取公开软件包。[PaperQA 官方项目](https://github.com/Future-House/paper-qa)

分词器是公开固定资源，可以从官方地址下载并核 SHA-256。在当前 shell 设置好上面的变量，再运行以下命令。

```sh
"$PQA_ENV/bin/python" - "$TOKENIZERS" <<'PY'
import hashlib
from pathlib import Path
import sys
from urllib.request import urlopen

url = "https://openaipublic.blob.core.windows.net/encodings/cl100k_base.tiktoken"
expected = "223921b76ee99bde995b7ff738513eef100fb51d18c93597a113bcffe865b2a7"
root = Path(sys.argv[1]).expanduser().resolve()
root.mkdir(parents=True, exist_ok=True)
with urlopen(url, timeout=60) as response:
    raw = response.read(4 * 1024 * 1024)
if hashlib.sha256(raw).hexdigest() != expected:
    raise SystemExit("公开分词器校验失败，请核对下载来源")
target = root / hashlib.sha1(url.encode()).hexdigest()
if target.exists() and target.read_bytes() != raw:
    raise SystemExit("该目录已有不同版本，请为本次环境指定新目录")
if not target.exists():
    with target.open("xb") as stream:
        stream.write(raw)
print(target)
PY
paper-literature engine-status
```

上述位置符合默认发现约定。在其他位置安装时，明确设置运行环境。配置中只登记路径。

```sh
export PAPERQA_ENGINE_PYTHON="/absolute/independent-env/bin/python"
export TIKTOKEN_CACHE_DIR="/absolute/public-tokenizer-cache"
paper-literature engine-status
```

`engine-status` 实际加载随包适配器、核 Python 包版本和分词器字节，报告 `ready`。查询时本机只读选定全文，返回原 PDF 页和允许分享的摘录。安装阶段下载的内容是公共软件和分词资源。

## Zotero 桌面版

打开 Zotero，在高级设置里允许本机应用与 Zotero 通信。工作流只访问项目已选定的个人库集合和条目。WSL 中能自动通过现有 Windows Python 工具链访问 Windows Zotero 的 loopback 接口，也可以在项目绑定中明确 `zotero_host=windows` 或 `native`。多份 PDF 附件时，在绑定的 `zotero_attachment_keys` 中按论文 ID 选定主文或所需版本。[Zotero 本地接口](https://www.zotero.org/support/dev/web_api/v3/local_api)

## 验证实际检索

从同一候选源码运行自造资料演示，输出目录使用新的项目数据路径。

```sh
"$PQA_ENV/bin/python" /absolute/webPaperWriting/examples/literature_corpus/run.py \
  --output-root /absolute/project-data/literature-trial \
  --engine-scripts /absolute/installed-package/paper_studio/references/engines
```

实际适配器位置由 `engine-status` 给出。对于已同步的真实项目，先用明确论文 ID 准备本轮原件，再从普通项目会话调用 `paper-literature query`。它会发现已配置的独立环境。没有该环境、缺分词器、原件不可读或 PDF 版本变化时，回执给出具体恢复动作。[项目文献流程](PROJECT_LITERATURE.md)
