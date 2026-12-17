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

包内包含建模、表格读写和控件所需的 Python 依赖，无需在银行环境中运行 Shell、pip 或联网。首次导入会校验并展开运行库，请为 `~/.cache/bank-model` 预留 500 MiB 空间。该目录需要允许加载动态库，也可以在首次导入前通过 `BANKML_CACHE_DIR` 指定私有缓存目录。系统需提供常用的 Linux 动态库。交互界面需要 Jupyter 前端支持 widgets。

![Bank-Model 首次打开的工作台](docs/未激活.png)

## 激活和使用

1. 点击右上角 **当前未激活许可证**。将 8 位机器码、项目名和到期日交给签发人，保留机器码前导零。收到 128 位许可证后在激活页粘贴并确认。
2. 在 **设置** 中确认目标字段和客户编号，默认是 `target` 和 `user_id`。返回 **数据**，点击 **导入**。可先加载模拟数据熟悉流程。
3. 在 **模型** 中新建模型，进入任务队列，新建任务并选择训练表及可选的验证表。程序在训练集内调参，使用全量训练数据建模和回评。外部验证表只用于评估。任务行尾的图标可查看指标、保存模型或进入打分。
4. 在 **打分** 中选择模型和预测表。所有表必须有客户编号，预测表允许缺少目标列。其余字段名称必须与训练时一致，顺序可以不同。

![模拟数据的训练和验证结果](docs/任务详情.png)

新安装默认将机器码和许可证保存在 `~/.local/share/bank-model/license`。如果 Jupyter 重启后会清空用户目录，请在首次导入前将 `BANKML_LICENSE_DIR` 设为仅本人可访问的持久目录。请勿在公开问题、截图或示例文件中提交真实客户数据、模型、机器码或许可证。
