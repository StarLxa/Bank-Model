# Bank-Model

在银行内网的 Jupyter 中导入客户宽表、训练模型并批量打分。**下载一个与内核架构匹配的 `.whl`，上传到工作目录即可。** 首次使用需要离线激活。

[下载正式版](https://github.com/StarLxa/Bank-Model/releases/latest) · [查看各版本](https://github.com/StarLxa/Bank-Model/releases) · [0.5.0 示例 Notebook](examples/快速开始.ipynb)

本页介绍主分支的 **0.5.0**。使用 **v0.4.2** 安装包时，请查看该版本的[使用说明](https://github.com/StarLxa/Bank-Model/blob/v0.4.2/README.md)和[示例 Notebook](https://github.com/StarLxa/Bank-Model/blob/v0.4.2/examples/快速开始.ipynb)。

### 0.5.0 兼容范围

Linux 64 位、glibc 2.17 及以上，常规带 GIL 的 CPython 3.6 至 3.15。按 **Jupyter 内核架构** 选择一个文件。可在 Notebook 中执行 `import os, sys` 和 `print(os.uname().machine, sys.version)` 查看。

| 内核架构 | 单文件交付包 | 约占空间 |
| --- | --- | ---: |
| Intel / AMD | `bank_model-0.5.0-py3-none-manylinux_2_17_x86_64.whl` | 61 MiB |
| ARM64 | `bank_model-0.5.0-py3-none-manylinux_2_17_aarch64.whl` | 56 MiB |

- CPython 3.10 至 3.13 会先检查当前内核。NumPy 1.26.4（3.13 使用 2.2.6）、Pandas 2.2.3、SciPy 1.15.3、LightGBM 4.6.0 和 PyArrow 20.0.0 的版本匹配且可正常导入时，优先使用当前内核。
- 依赖缺失、版本不匹配、初始化检查时动态库加载失败、已加载的加密库不兼容，或内核是 3.6 至 3.9、3.14、3.15 时，自动切换到随包提供的 CPython 3.10.22。工作台始终显示在原内核。两条路径复用同一套许可证、界面和建模核心。
- 选择在初始化时完成。通过 `bankml.runtime_mode` 查看 `native` 或 `embedded`。初始化之后发生的依赖加载、许可、数据和训练错误会直接提示。升级或切换包请重启内核。
- 在内置模式下，表格留在内置解释器中。可用 `len(result)`、`result.head()`、`result["score"]` 查看，宿主已安装 Pandas 时也可用 `result.to_pandas()` 复制到当前内核。传入宿主 DataFrame 时需要在内存中复制，大表建议传入 CSV、Parquet 或 PQT 路径，打分时使用 `predict_to_csv`。

### 启动工作台

已安装 wheel 时，在新内核中运行以下代码即可。

```python
import bankml

app = bankml.ui()
app
```

### 直接从 wheel 加载工作台

建议从干净的内核开始。在导入 NumPy 等建模库之前执行下列单元格。

```python
import os, sys
from pathlib import Path

wheel = Path(f"bank_model-0.5.0-py3-none-manylinux_2_17_{os.uname().machine}.whl")
sys.path.insert(0, str(wheel.resolve(strict=True)))

import bankml

app = bankml.ui()
app
```

- 激活后执行 `bankml.check()` 查看运行环境和版本。执行 `bankml.runtime_path` 查看当前依赖目录。换版本后请重启内核。
- 离线包包含内置解释器、建模依赖、控件的 Python 组件和 GNU OpenMP。首次调用会在选定的私有目录校验并展开所需文件。请预留 500 MiB，目录需要允许加载动态库。直接导入和安装后导入使用相同的缓存机制。工作台不执行安装命令、不启动子进程，也不需要联网。
- 备用目录生效时，CPython 3.6 和 3.7 会停止写入新字节码缓存，较新版本会将缓存重定向到备用目录。Jupyter 服务、内核在导入本包前的操作以及用户自己的代码仍由平台管理。
- 工作台使用 Jupyter 现有的 IPython 内核和前端 widgets 渲染能力。前端未启用控件时，激活后可在同一个 Notebook 内使用下文的 Python API 训练、保存、加载和打分。wheel 不修改行方 Jupyter 服务端配置。

首次调用会先在默认缓存、许可和输出目录尝试写入。若无法使用，程序会尝试预设的备用目录。无法自动创建最后一级目录时，请按提示联系管理员或手动创建，再执行启动单元格。在 `app.work_dir` 查看实际输出位置。备用目录启用后，模型和打分结果只能保存到该目录内。如果平台禁止在默认位置尝试写入，请先确认使用条件。

![Bank-Model 首次打开的工作台](docs/未激活.png)

## 激活和使用

1. 点击右上角 **当前未激活许可证**。将 8 位机器码、项目名和到期日交给签发人，保留机器码前导零。收到 128 位许可证后在激活页粘贴并确认。
2. 在 **设置** 中确认目标字段和客户编号，默认是 `target` 和 `user_id`。返回 **数据**，点击 **导入**。可先加载模拟数据熟悉流程。
3. 在 **模型** 中新建模型，进入任务队列，新建任务并选择训练表及可选的验证表。程序在训练集内调参，使用全量训练数据建模和回评。外部验证表只用于评估。任务行尾的图标可查看指标、保存模型或进入打分。
4. 在 **打分** 中选择模型和预测表。所有表必须有客户编号，预测表允许缺少目标列。其余字段名称必须与训练时一致，顺序可以不同。

![模拟数据的训练和验证结果](docs/任务详情.png)

首次使用新的许可目录需要激活。默认保存在 `~/.local/share/bank-model/license`，使用备用目录时保存在其中的 `.bankml-license` 子目录。请勿在公开问题、截图或示例文件中提交真实客户数据、模型、机器码或许可证。
