# Bank-Model

在银行内网的 Jupyter 中导入客户宽表、训练模型并批量打分。**下载一个与内核架构匹配的 `.whl`，上传到工作目录即可。** 首次使用需要离线激活。

[下载正式版](https://github.com/StarLxa/Bank-Model/releases/latest) · [查看各版本](https://github.com/StarLxa/Bank-Model/releases) · [下载示例 Notebook](examples/快速开始.ipynb)

## 选择安装包

当前支持 **Linux、CPython 3.10 和 glibc 2.28 及以上版本**。请在实际运行模型的 Notebook 里执行以下代码。选包时以输出的内核环境为准。

```python
import os, sys
print(sys.platform, sys.implementation.name, sys.version.split()[0], os.uname().machine)
```

| 内核架构 | 下载文件名的结尾 | 大小约 |
| --- | --- | ---: |
| `x86_64` · Intel / AMD | `manylinux_2_28_x86_64.whl` | 114 MiB |
| `aarch64` · ARM64 | `manylinux_2_28_aarch64.whl` | 104 MiB |

发行页提供 `SHA256SUMS` 用于核对文件。GitHub 自动生成的 Source code 压缩包仅包含本仓库内容，无法直接用于建模。

## 在 Jupyter 中启动

### 指定银行允许写入的目录

从 v0.4.2 起，如果 wheel 已经安装在当前 Jupyter 内核中，在新内核的第一个单元格执行以下代码即可。请把示例路径换成银行分配给当前用户的可写持久目录。

```python
import bankml

app = bankml.ui(tmp_path="/data/my_project")
app
```

直接加载 wheel 时，先按下文把文件加入模块搜索路径，再用同样的 `tmp_path` 参数启动。无需指定工作目录时，`bankml.ui()` 仍可使用。

| 文件 | 指定 `tmp_path` 后的位置 |
| --- | --- |
| 依赖缓存、展开临时文件和 Python 字节码缓存 | `tmp_path/.bankml-cache/`。已安装的包直接读取原有依赖 |
| 机器码、许可证及其临时文件 | `tmp_path/.bankml-license/` |
| 界面中保存和加载的模型、导出的打分结果 | 相对路径按 `tmp_path` 解析，绝对路径按填写的位置读写 |

首次使用新目录需要激活。重启后指定同一路径可复用机器码和许可证。请勿清空许可目录。指定的目录优先于 `BANKML_CACHE_DIR` 和 `BANKML_LICENSE_DIR`。不可写时会提示错误，不会改用其他目录。

请在访问 `bankml.license_status()`、`bankml.runtime_path` 或其他业务接口前调用 `ui(tmp_path=...)`。同一内核共用运行库和许可状态，切换目录前请重启内核。该参数同时设置当前内核的 Python 字节码缓存位置 `sys.pycache_prefix`，不改变 Notebook 当前目录。导入原始数据时的相对路径仍以 Notebook 当前目录为准。可通过 `app.tmp_path` 查看工作目录。

### 直接从 wheel 加载

把一个匹配的 wheel 放入 Notebook 当前工作目录，重启内核，在导入建模库前执行以下单元格。

```python
import os, sys
from pathlib import Path

wheel, = Path.cwd().glob(f"bank_model-*-cp310-cp310-manylinux_2_28_{os.uname().machine}.whl")
sys.path.insert(0, str(wheel))
import bankml

app = bankml.ui()
app
```

包内包含建模、表格读写和控件所需的 Python 依赖，无需在银行环境中运行 Shell、pip 或联网。直接从 wheel 加载时，首次调用接口会校验并展开运行库，请为 `~/.cache/bank-model` 预留 500 MiB 空间。该目录需要允许加载动态库，也可以在首次导入前通过 `BANKML_CACHE_DIR` 指定私有缓存目录。系统需提供常用的 Linux 动态库。交互界面需要 Jupyter 前端支持 widgets。

![Bank-Model 首次打开的工作台](docs/未激活.png)

## 激活和使用

1. 点击右上角 **当前未激活许可证**。将 8 位机器码、项目名和到期日交给签发人，保留机器码前导零。收到 128 位许可证后在激活页粘贴并确认。
2. 在 **设置** 中确认目标字段和客户编号，默认是 `target` 和 `user_id`。返回 **数据**，点击 **导入**。可先加载模拟数据熟悉流程。
3. 在 **模型** 中新建模型，进入任务队列，新建任务并选择训练表及可选的验证表。程序在训练集内调参，使用全量训练数据建模和回评。外部验证表只用于评估。任务行尾的图标可查看指标、保存模型或进入打分。
4. 在 **打分** 中选择模型和预测表。所有表必须有客户编号，预测表允许缺少目标列。其余字段名称必须与训练时一致，顺序可以不同。

![模拟数据的训练和验证结果](docs/任务详情.png)

未指定 `tmp_path` 时，新安装默认将机器码和许可证保存在 `~/.local/share/bank-model/license`。如果 Jupyter 重启后会清空用户目录，请在首次导入前将 `BANKML_LICENSE_DIR` 设为仅本人可访问的持久目录。请勿在公开问题、截图或示例文件中提交真实客户数据、模型、机器码或许可证。
