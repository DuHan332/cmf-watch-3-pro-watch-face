# cmf-watch-3-pro-watch-face

面向 **CMF Watch 3 Pro**（兼容 CMF Watch Pro 2）的表盘开发仓库与工具链，参考 [fmctools/fmc](https://github.com/fmctools/fmc) 与 [fmctools/cmf-watch-utils](https://github.com/fmctools/cmf-watch-utils) 的 WFDL `.bin` 规范实现，支持将 `.bin` 表盘解包为可编辑的 `face.json` + PNG 素材、实时渲染主表盘/AOD 预览、并按手表固件安全要求重新打包。

---

## 目录结构

```text
.
├── cmfwf/                 # 解包 / 打包 / 校验 / 预览 Python 工具链
├── templates/
│   ├── GD.bin             # 归档的原始基准表盘模板（只读保留）
│   └── GD/                # GD.bin 解包后的模板工程
│       ├── face.json      # FMC 兼容节点树与资源清单
│       ├── assets/        # 76 张按用途命名的可编辑 PNG 素材
│       └── previews/      # 工具链渲染的主表盘 & AOD 预览图
├── watchfaces/            # 基于模板新建的自定义表盘工程目录
├── tests/                 # 字节级 round-trip、LZ4 规则与安全校验测试
└── pyproject.toml
```

---

## 环境要求

- Python `>= 3.10`
- 必需依赖：`Pillow`（`pip install Pillow`）
- 可选加速：`lz4`（`pip install lz4`，安装后自动使用与原厂一致的 LZ4 HC-12 压缩；未安装时自动使用内置纯 Python 严格合规 LZ4 编码器）

无需额外安装即可在仓库根目录直接运行 `python3 -m cmfwf ...`；如需全局命令 `cmfwf`，可执行：

```bash
pip install -e .
```

---

## 快速上手（基于 GD 模板开发新表盘）

### 1. 从 `GD` 模板创建新工程

```bash
python3 -m cmfwf new MyDial
```

会在 `watchfaces/MyDial/` 下复制一份完整的 `face.json` + `assets/`，并自动同步更新表盘名称与头部 `nameRaw`（保留 `+0x17` 尾字节）。

### 2. 编辑素材或布局

- **替换图片**：直接修改 `watchfaces/MyDial/assets/` 下的 PNG（例如 `001_main_bg.png`、`049_main_hand_hour.png`、`053_aod_bg.png`）。
- **调整布局/组件**：编辑 `watchfaces/MyDial/face.json` 中的 `x`/`y` 坐标、`pivotX`/`pivotY` 指针轴心、`meta` 数据源 ID 等。

### 3. 渲染本地预览（主表盘 + AOD）

```bash
python3 -m cmfwf preview watchfaces/MyDial --circle --time 10:09:36 --battery 80 --weekday 4 --day 8
```

预览图输出至 `watchfaces/MyDial/previews/normal.png` 与 `aod.png`。

### 4. 重新打包为 `.bin` 并自动校验

```bash
python3 -m cmfwf pack watchfaces/MyDial dist/MyDial.bin --auto-preview
```

- `--auto-preview`：根据修改后的主表盘与 AOD 自动重新渲染并回写 `270×270` 缩略图资源（`0x28`）。
- 打包时自动完成：
  - 按最新 PNG 尺寸与颜色格式（`cf=4/5/13/14/24`）重新编码并压缩为**符合手表固件尾块规范的原始 LZ4 块**；
  - 重算所有资源的绝对文件偏移与块长度（若多帧 `0x61`/`0x71` 非末帧块长超过 `u16` 上限则自动升级为 `0x01` 绝对偏移表）；
  - 重算头部/树区原始 CRC32、资源区原始 CRC32，并写入字节完全一致的 36 字节尾部；
  - 执行 Watch 3 Pro 防变砖/防重启安全校验。

---

## CLI 命令一览

| 命令 | 说明 |
| --- | --- |
| `python3 -m cmfwf info <bin或目录> [--tree] [--resources]` | 查看表盘元信息、TLV 控件树、资源列表及 Watch 3 Pro 内存占用 |
| `python3 -m cmfwf unpack <in.bin> <out_dir> [--preview] [--circle] [--keep-raw]` | 解包 `.bin` 为 `face.json` + 语义化命名的 PNG 素材 |
| `python3 -m cmfwf pack <proj_dir> <out.bin> [--auto-preview] [--no-validate]` | 重新打包并执行完整 Watch 3 Pro 安全校验 |
| `python3 -m cmfwf verify <in.bin>` | 独立校验 `.bin` 的 CRC32、头尾一致性、LZ4 尾块合规性及内存/尺寸上限 |
| `python3 -m cmfwf preview <bin或目录> [-o dir] [--time HH:MM:SS] [--circle]` | 渲染 `466×466` 主表盘与 AOD 预览图 |
| `python3 -m cmfwf new <name> [--display-name NAME]` | 基于 `templates/GD` 脚手架创建新表盘工程 |

---

## Watch 3 Pro 固件规范与内置安全检查

工具链默认按 **CMF Watch 3 Pro** 实测约束做严格拦截（参考 FMC Tools `budget.ts`/`bin.ts` 与 `cmf-watch-utils`）：

1. **头尾与 CRC32**：36 字节头部与 36 字节尾部必须逐字节一致；使用 IEEE 反射原始 CRC32（多项式 `0xEDB88320`，初值 `0`，无末尾异或）。
2. **严格 LZ4 尾块规则**：手表固件调用 `LZ4_decompress_safe`，长度 ≥ 13 字节的块必须以纯字面量收尾（末尾字面量 ≥ 5 字节，且匹配不可起始于末尾 12 字节内或伸入末尾 5 字节），否则表盘会黑屏。工具链压缩与校验均强制执行该规则。
3. **AOD 缩略图检查**：若包含息屏表盘（`0x22`），必须保留 `0x28` 预览缩略图，防止 Watch 3 Pro 进入 AOD 重启循环。
4. **单图尺寸上限**：默认硬限制单边 `≤ 480 px`（原厂安全值 `≤ 470 px`；表盘分辨率 `466×466`），包体总大小 `≤ 32 MiB`。
5. **Watch 3 Pro 显存/堆预算**：单屏同时显示的解码资源总内存（`ResFbHeap`）限制在 `≤ 5.0 MB`（`5,000,000 B`），防止触发固件 `MllcFailedHook` 导致重启循环。

---

## 运行测试

```bash
python3 -m unittest discover -s tests -v
```
