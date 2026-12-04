# APRIL 预处理

[English](april.md) | **简体中文**

## 概述

部分厂商 DEB 需要修改包信息或文件才能用于 AOSC OS。ASMR 保存各应用的手写 APRIL
TOML 规则，并随 Catalog 编译为 JSON。APRIL 格式和执行引擎由上游 April 维护，
ASMR 维护实际应用的规则。

只有标记了 `external = true` 的应用，才能为 `direct-deb` 或 `browser-assisted-deb`
installer 添加预处理。规则属于安装代码，维护者须审核脚本替换、文件操作及包信息改动。
`app.toml` 仍然禁止 Shell 命令和脚本。

CI 只校验和编译文件，不执行规则、脚本或 appam，也不下载厂商 DEB 或补丁资源。
CI 通过不代表软件包已经通过安装测试。

## 示例

在 `app.toml` 中目标 `[[installers]]` 声明之后加入：

```toml
[installers.preprocessing]
kind = "april"
rules = ["preprocessing/april.toml"]
```

该 installer 的 `artifact.expected_package_names` 必须包含 `sample-assisted-app`。
在 `preprocessing/april.toml` 中写入单个 APRIL 对象：

```toml
schema = "0"
name = "sample-assisted-app"
compatible_versions = ">=1.0 && <2.0"

[overrides]
depends = ["+libc6"]
```

这是格式示例，不是经过验证的厂商包转换规则。仓库示例位于
`examples/manual/apps/sample-assisted-app/preprocessing/april.toml`。
编译结果为单元素 JSON 数组，不附加 ASMR 外层对象：

```json
[
  {
    "schema": "0",
    "name": "sample-assisted-app",
    "compatible_versions": ">=1.0 && <2.0",
    "overrides": {"depends": ["+libc6"]}
  }
]
```

应用详情中的 installer 引用改写为：

```json
{"kind": "april", "rules": ["apps/sample-assisted-app/preprocessing/april.json"]}
```

## 文件结构

```text
manual/apps/<id>/app.toml
manual/apps/<id>/preprocessing/april.toml
manual/apps/<id>/preprocessing/older-release.toml
    ↓ asmr build
dist/v1/apps/<id>.json
dist/v1/apps/<id>/preprocessing/april.json
dist/v1/apps/<id>/preprocessing/older-release.json
```

每个源文件是一个 `schema = "0"` 的 TOML 对象，直接放在所属应用的 `preprocessing/`
目录下，不得嵌套子目录。文件名匹配 `[a-z0-9][a-z0-9._-]*\.toml`：以小写 ASCII 字母或
数字开头，其余字符可用小写字母、数字、点、下划线和连字符。

`rules` 是非空、不重复的应用相对路径列表。不允许绝对路径、目录穿越、引用其他应用文件，
也不允许通过符号链接逃逸所属应用的预处理目录。该目录内每个 TOML 文件都必须被至少一个
installer 引用；多个 installer 可以复用同一文件，列表顺序会保留。

每个源文件生成相对于 `dist/v1/` 根目录的 `apps/<id>/preprocessing/<stem>.json`。
构建工具改写 installer 引用，并将每个 JSON 文件的路径、SHA-256 摘要和字节数纳入
`manifest.json`。修改规则会改变 `catalog_revision`。维护时将 TOML 源文件与 `app.toml`
一起提交，不要编辑或提交生成的 `dist/` 文件。

## 字段

ASMR 按上游提交 `ad9ac51e34487d5bbda8c41799b50c22529f5275` 的
[`src/april.rs`](https://github.com/AOSC-Dev/april/blob/ad9ac51e34487d5bbda8c41799b50c22529f5275/src/april.rs)
检查输入类型，并增加 Catalog 引用检查。未知字段会被拒绝。上游 JSON Schema 的枚举类型
和 `controls` 与 Rust 实现存在不一致；Rust 输入类型未实现 `controls`，此处不支持该字段。

| 根字段 | 约束 |
| --- | --- |
| `schema` | 必填字符串，只能为 `"0"`。 |
| `name` | 必填字符串，必须匹配引用它的 installer 的 `artifact.expected_package_names` 之一，标识原始包。 |
| `compatible_versions` | 必填非空字符串。CI 不求值版本表达式，按原值传递。 |
| `overrides` | 必填表，可以为空。 |
| `total_conversion` | 可选布尔值，上游默认为 `false`。为 `true` 时，`overrides` 必须包含 `name`、`version`、`arch`、`installed_size`、`section`、`description` 和 `depends`。 |
| `files` | 可选表，将包内文件路径映射到操作。 |

编辑器 Schema 为源对象使用的 `schemas/april.schema.json`，以及生成单元素数组使用的
`schemas/april-dist.schema.json`。

### 包信息覆盖

| `overrides` 中的字段 | 类型 |
| --- | --- |
| `name`、`version`、`arch`、`section`、`description` | 字符串 |
| `essential` | 布尔值 |
| `installed_size` | 64 位无符号整数 |
| `depends`、`recommends`、`suggests`、`enhances`、`pre_depends`、`breaks`、`conflicts`、`replaces`、`provides`、`conffiles` | 字符串数组 |
| `scripts` | 表，可选字符串字段为 `preinst`、`postinst`、`prerm`、`postrm`、`triggers` |

这里列出可接受的数据类型，不保证固定版本引擎已完整实现所有字段的执行路径。依赖某项覆盖
前须核对上游行为。脚本字段保存内容，不是 ASMR 源文件引用；上游以空脚本字符串表示删除。

### 文件操作

每个 `files."<包内路径>"` 表包含 `action`、可选的 `phase` 和按操作要求填写的 `arg`。
`phase` 只能为 `unpack` 或 `postinst`，上游默认使用 `unpack`。

| `action` | `arg` |
| --- | --- |
| `remove`、`track`、`mkdir` | 省略 |
| `move`、`copy`、`link`、`patch`、`binary-patch`、`divert`、`overwrite`、`add` | 字符串 |
| `chmod` | 0 至 65535 的整数（Rust `u16`） |

APRIL 内部的文件路径和资源定位符是引擎输入，与 ASMR 的规则文件引用不同。
ASMR 将其作为数据保留，不解析或下载补丁资源。

## 维护与使用

1. 检查原始 DEB 的包名、架构、版本、control 字段和脚本。在 PR 中说明每项覆盖的原因及
   测试过的版本。
2. 同时添加规则和 installer 引用。修改复用的规则时，检查所有引用它的 installer。
   按安装代码审核脚本内容、文件目标路径和资源来源。
3. 运行 `make check ABBS_TREE=../aosc-os-abbs`、`make check-examples` 和 `make test`。
   使用 `python3 tools/asmr.py build --abbs-tree ../aosc-os-abbs` 构建并检查生成规则及
   installer 路径。只构建示例时使用 `python3 tools/asmr.py build --root examples`。
4. 另行记录包重构或安装测试及其客户端、April 版本。厂商更新 DEB 后重新核对规则。

消费规则的客户端必须校验原始 DEB，再选择匹配该包和版本的一条规则。保留列表顺序不代表
可以盲取数组首项。固定版本上游
[`src/main.rs`](https://github.com/AOSC-Dev/april/blob/ad9ac51e34487d5bbda8c41799b50c22529f5275/src/main.rs)
仍将版本选择标记为 TODO，直接使用首项，直接安装模式也未实现。本次 Catalog 支持不构成
端到端安装实现，也不修改客户端、April 或 amo。

不支持预处理的客户端必须拒绝该 installer 入口，不得静默跳过规则。发布者须根据实际客户端
支持情况设置 `manual/repository.toml` 中的 `minimum_client_version`，该值会写入 manifest。
CI 无法仅凭存在规则就判定客户端兼容性。
