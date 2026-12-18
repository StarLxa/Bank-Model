# Bank-Model

在银行内网的 Jupyter 中导入客户宽表、训练模型、独立验证并批量打分。**下载一个与内核架构匹配的 `.whl`，上传到工作目录即可。** 首次使用需要离线激活。

[下载正式版](https://github.com/StarLxa/Bank-Model/releases/latest) · [查看各版本](https://github.com/StarLxa/Bank-Model/releases) · [0.5.4 示例 Notebook](examples/快速开始.ipynb)

本页适用于 **v0.5.4**。旧版请查看 [v0.5.3 使用说明](https://github.com/StarLxa/Bank-Model/blob/v0.5.3/README.md)、[v0.5.2 使用说明](https://github.com/StarLxa/Bank-Model/blob/v0.5.2/README.md)、[v0.5.1 使用说明](https://github.com/StarLxa/Bank-Model/blob/v0.5.1/README.md)、[v0.5.0 使用说明](https://github.com/StarLxa/Bank-Model/blob/v0.5.0/README.md) 或 [v0.4.2 使用说明](https://github.com/StarLxa/Bank-Model/blob/v0.4.2/README.md)。

### 0.5.4 兼容范围

Linux 64 位、glibc 2.17 及以上，常规带 GIL 的 CPython 3.6 至 3.15。按 **Jupyter 内核架构** 选择一个文件。可在 Notebook 中执行 `import os, sys` 和 `print(os.uname().machine, sys.version)` 查看。

使用 pip 安装下表的双标签包时，最低支持 pip 19.3。请保留完整文件名，`manylinux_2_17` 和 `manylinux2014` 表示相同的 glibc 2.17 要求。直接从文件导入时无需 pip。

| 内核架构 | 单文件交付包 | 约占空间 |
| --- | --- | ---: |
| Intel / AMD | `bank_model-0.5.4-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl` | 61 MiB |
| ARM64 | `bank_model-0.5.4-py3-none-manylinux_2_17_aarch64.manylinux2014_aarch64.whl` | 56 MiB |

- CPython 3.10 至 3.13 会先检查当前内核。NumPy 1.26.4（3.13 使用 2.2.6）、Pandas 2.2.3、SciPy 1.15.3、LightGBM 4.6.0 和 PyArrow 20.0.0 的版本匹配且可正常导入时，优先使用当前内核。
- 依赖缺失、版本不匹配、初始化检查时动态库加载失败、已加载的加密库不兼容，或内核是 3.6 至 3.9、3.14、3.15 时，自动切换到随包提供的 CPython 3.10.22。工作台始终显示在原内核。两条路径复用同一套许可证、界面和建模核心。
- 选择在初始化时完成。通过 `bankml.runtime_mode` 查看 `native` 或 `embedded`。初始化之后发生的依赖加载、许可、数据和训练错误会直接提示。升级或切换包请重启内核。
- 在内置模式下，表格留在内置解释器中。可用 `len(result)`、`result.head()`、`result["score"]` 查看，宿主已安装 Pandas 时也可用 `result.to_pandas()` 复制到当前内核。传入宿主 DataFrame 时需要在内存中复制，大表建议传入 CSV、Parquet 或 PQT 路径，打分时使用 `predict_to_csv`。

### 启动工作台

v0.5.3 修复了部分旧版 Jupyter 前端搭配 ipywidgets 8 时工作台显示空白、页签与折叠面板标题缺失的问题。两个界面都使用兼容样式，不改变同一内核中的其他控件。升级后请重启内核，直接加载时请将文件名改为本次上传的新版本。

已安装 wheel 时，在新内核中运行以下代码即可。

```python
import bankml

app = bankml.ui()
app
```

将 `bankml.ui()` 换成 `bankml.dt_ui()` 可打开 Datatist Model 界面，隐藏特征数、字段预览和特征权重。两个界面共享同一授权项目的工作台。切换界面不改变 Python 的数据访问权限。

**升级提示**　升级前请先保存旧内核里仍需使用的模型和结果，再重启内核。新版本会自动保存此后导入的工作副本和训练完成的模型。旧版本中只存在于内存的内容无法自动恢复。

### 直接从 wheel 加载工作台

建议从干净的内核开始。在导入 NumPy 等建模库之前执行下列单元格。

```python
import os, sys
from pathlib import Path

arch = os.uname().machine
wheel = Path(f"bank_model-0.5.4-py3-none-manylinux_2_17_{arch}.manylinux2014_{arch}.whl")
sys.path.insert(0, str(wheel.resolve(strict=True)))

import bankml

app = bankml.ui()
app
```

- 激活后执行 `bankml.check()` 查看运行环境和版本。执行 `bankml.runtime_path` 查看当前依赖目录。换版本后请重启内核。
- 离线包包含内置解释器、建模依赖、控件的 Python 组件和 GNU OpenMP。首次调用会在选定的私有目录校验并展开所需文件。请预留 500 MiB，目录需要允许加载动态库。直接导入和安装后导入使用相同的缓存机制。本地文件导入与建模无需联网，平台数据源通过行方提供的读取接口访问。
- 备用目录生效时，CPython 3.6 和 3.7 会停止写入新字节码缓存，较新版本会将缓存重定向到备用目录。Jupyter 服务、内核在导入本包前的操作以及用户自己的代码仍由平台管理。
- 工作台使用 Jupyter 现有的 IPython 内核和前端 widgets 渲染能力。前端未启用控件时，激活后可在同一个 Notebook 内参考示例 Notebook 的 Python API 训练、保存、加载和打分。wheel 不修改行方 Jupyter 服务端配置。

首次调用会先在默认缓存、许可和输出目录尝试写入。若无法使用，程序会依次尝试预设的备用目录。无法自动创建最后一级目录时，请按提示联系管理员或手动创建，再执行启动单元格。在 `app.work_dir` 查看实际输出位置。备用目录启用后，模型和打分结果只能保存到该目录内。如果平台禁止在默认位置尝试写入，请先确认使用条件。

## 激活和使用

1. 点击右上角 **当前未激活许可证**。将 8 位机器码、项目名和到期日交给签发人，保留机器码前导零。收到 128 位许可证后在激活页粘贴并确认。
2. 在 **设置** 中确认目标字段和客户编号，默认为 `target` 和 `user_id`。在 **数据** 页点击 **导入**，或直接使用内置的训练和验证测试表。所有数据都必须有客户编号。缺少目标列的表仅可用于打分。
3. 在 **模型** 中新建模型，进入 **训练任务**，点击 **新建训练任务** 选择训练集。程序在训练集内部交叉验证选参，使用全量训练数据建模和回评。内存紧张时自动分批构建训练数据。
4. 操作列提供 **任务详情、重新训练、删除**。后两项需要二次确认。重新训练成功后才替换原模型。删除任务时保留数据、验证历史、打分历史和 CSV。模型正在被使用时无法删除。
5. 在 **验证** 页选择已训练的模型和一张含目标的表，可多次独立验证，查看 AUC、KS、Lift 和正样本率。在 **打分** 页选择模型和预测表，操作列可预览结果或生成 CSV 下载链接。验证和打分单独排队，字段顺序可以不同。
6. 重新打开工作台会恢复已保存的数据、模型、设置与任务历史。中断的任务需要手动重新提交。打分结果文件留空时，客户明细仅在原内核可用。指定新 CSV 后，只要原文件保持不变即可跨内核下载。

## 数据导入与正样本比例

在 **数据 → 导入** 中选择来源。数据列表用目标值为 1 的行数除以总行数，显示两位小数的百分比。没有目标字段时显示「—」。更改设置并保存后，按新目标字段重新计算。

在提供图灵读取接口的非 Spark 内核中，两个界面会按可用接口增加 Hive 和 HDFS 选项。远程读取需要平台的访问权限。请先在 **设置** 中确认客户编号和目标字段。

- **单表导入** 支持填写 Hive 的 `库名.表名` 或一条只读 SELECT 查询，可使用 WITH。HDFS 支持带表头的 UTF-8 CSV 和 Parquet，按格式选择入口，每行填写一个完整的 `hdfs://` 文件地址。多文件需字段一致。
- **合并训练集** 可为训练数据和目标数据分别选择 Hive 或 HDFS。目标表必须恰好有客户编号与目标字段两列，目标值为 0 或 1。重复客户的目标值一致时合并为一条，冲突时报错。训练表按原顺序只保留匹配行，已有的目标列由目标表替换。未匹配的客户会被排除，训练表内的重复行会保留。
- 下载和合并在平台指定目录完成。导入结束会清理本次中转文件。合并模式仅保存合并后的工作副本，不修改原始表。工作台用查询摘要标识自定义 SQL 数据来源，平台自身的日志和 Notebook 保存规则仍然适用。

## 工作副本与数据保护

**导入会将包含客户明细的完整数据另存为 Parquet 副本。** 请确认工作目录有足够的可用空间并符合数据管理要求。数据和模型保存在 `.bankml-workspace/` 下，未额外加密。悬停在数据列表的「已保存工作副本」可查看实际路径。确认移除仅删除程序保存的数据副本，不修改原文件。任务正在使用数据时不能移除。

首次使用新的许可目录需要激活。默认保存在 `~/.local/share/bank-model/license`，使用备用目录时保存在其中的 `.bankml-license` 子目录。请勿在公开问题、截图或示例文件中提交真实客户数据、模型、机器码或许可证。
