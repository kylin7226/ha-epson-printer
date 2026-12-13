# Epson Printer

[![GitHub Release][releases-shield]][releases]
[![GitHub Activity][commits-shield]][commits]
[![License][license-shield]][license]
[![hacs][hacs-badge]][hacs]
[![Home Assistant][ha-badge]][ha]

> 📘 **[中文文档](#中文文档) | [English](#english)**

Home Assistant 爱普生打印机集成 —— 墨水量、打印页数统计、打印机状态、IPP 实时监控，以及 RAW 9100 / IPP 631 打印控制。

> **灵感来源**：[ha-epson-ecotank-stats](https://github.com/wwerther/ha-epson-ecotank-stats)。
> 在其基础上扩展了 IPP 监控、打印机控制服务（含统一打印入口），以及更广泛的机型支持。

---

<a name="中文文档"></a>
# 中文文档

## 📋 功能特性

- **🖨️ 墨水量** —— 黑 / 青 / 品红 / 黄 百分比
- **📄 打印页数** —— 总计、黑白、彩色、双面、单面，以及按功能（打印/复印/扫描/传真）、按纸张尺寸、按打印语言的细分统计
- **✅ 打印机状态** —— Epson Connect 状态、固件版本、序列号、MAC、型号、维护箱寿命、扫描仪状态
- **📅 首次打印日期** ——（打印机支持时显示，否则不可用）
- **🔌 IPP 实时监控** —— 打印机实时状态、运行时间、队列任务数、是否接受任务、每分钟页数（打印机支持时）
- **🛠️ 打印控制** —— 统一 `print` 服务（智能路由）+ 维护类服务：
  - 打印文本 / 文件（PDF、图片等）
  - 打印 Office 文档（Word / Excel 等，经 LibreOffice 转 PDF）
  - 清洗打印头（轻 / 深度）
  - 喷嘴检查图案
- **⏱️ 自适应轮询间隔** —— 在线时按选项里配置的间隔（默认 5 分钟）**全量**拉取；离线时自动放慢到该间隔的 **2 倍**（默认 10 分钟），且只探测状态页（不查维护页、不查 IPP），恢复在线后立刻切回
- **📴 离线友好** —— 打印机没开机 / 待机 / 掉线时**不会**变成「不可用」、也不会刷错误日志：所有实体保持最后一次读到的数值（墨量、页数等），只有「连接状态」实体从「在线」转为「离线」，并记录上线 / 离线的时间点
- **🔍 自动发现** —— 支持 mDNS / zeroconf 局域网发现，也可手动输入 IP
- **🖨️ 打印状态** —— `print_status` 归一化为「空闲 / 打印中 / 错误 / 离线」，采值走 HTTP，自动化可直接判断是否在打印；`refresh` 按钮可立即轮询一次，不用等下一个周期
- **🎚️ 功能开关** —— 机型读不到的数据（页数统计、IPP 实时状态、诊断信息）默认关闭，按需在选项里打开；关掉的组不会创建实体、也不会注册动作，界面不会出现永远 `unknown` 的行
- **🎨 官方品牌图标** —— 采用爱普生官方图标（`brand/icon.png`、`brand/logo.png`）

---

## ✅ 支持的打印机

适用于任何带**内置 Web 服务器**的爱普生打印机（多数 EcoTank、WorkForce、Expression 系列）。

| 打印机 | 墨水 | 页数 | 状态 | IPP | RAW |
|---------|:---:|:-----:|:------:|:---:|:---:|
| EcoTank L3250 | ✅ | ✅ | ✅ | ⚠️ 部分 | ✅ |
| EcoTank L4160 / L4260 | ✅ | ✅ | ✅ | ✅ | ✅ |
| WorkForce 系列 | ✅ | ✅ | ✅ | ✅ | ✅ |
| Expression 系列 | ✅ | ✅ | ✅ | ⚠️ 部分 | ✅ |
| 其他型号 | ✅ | ✅ | ✅ | 视情况 | ✅ |

> **注意**：消费级打印机可能不支持全部 IPP 属性（如 `printer-state`、`queued-job-count`）。
> 缺失的属性会优雅地回退为 `unknown` —— 即使没有 IPP，集成也能完整工作。

---

## 📴 离线行为（重要）

打印机不是常在线设备（会关机、待机、掉 Wi-Fi），因此本集成把「离线」当作**正常状态**处理：

| 情况 | 表现 |
|------|------|
| 打印机离线 | 所有实体**保持可用**，显示**最后一次成功读取的数值**（墨量、页数、序列号等） |
| 轮询节奏 | 在线按选项配置（默认 **5 分钟**，全量：状态页 + 维护页 + IPP，并发）→ 离线 **2 倍间隔**（默认 10 分钟，只探状态页，维护页/IPP 不查询、沿用缓存）→ 恢复后立刻切回并做一次全量刷新 |
| 连接状态实体 | `sensor.xxx_connection_status` 从 `在线` 变为 **`离线`**，属性记录 `last_success`（最后成功读取）、`last_online`（最后上线）、`last_offline`（最后离线）三个时间点 |
| `ipp_state` | 显示 `offline`（不会显示已经过期的 `idle`） |
| 日志 | 离线时只在**首次**掉线时写一条 `info`，之后不再刷屏，**不会**出现 `error`/`UpdateFailed` |
| HA 重启时打印机正好离线 | 从 `.storage` 缓存恢复最后一次的墨量等数值**以及离线时间点**，实体照常创建 |
| 重启后首次上线 | 自动重载一次集成，补齐依赖机型数据的实体（墨量颜色、分项计数、诊断） |
| 打印机重新上线 | 自动恢复刷新，日志记录一条 `info`（back online） |

> 也就是说：状态是**「不可用(error)」→「离线」**的转变 —— 掉线不再是一个错误，而只是一个状态，历史数值不会丢失。

---

## ⚙️ 安装

### HACS（推荐）

1. 确保你的 Home Assistant 已安装 [HACS](https://hacs.xyz/)。
2. 进入 **HACS → 集成 → 右上角三个点 → 自定义仓库**。
3. 添加仓库地址：`https://github.com/C3H3-AI/ha-epson-printer`
4. 分类选择：**集成（Integration）**
5. 点击 **下载 / 安装**。
6. 重启 Home Assistant。

### 手动安装

1. 下载最新的 Release 压缩包。
2. 将 `custom_components/epson_printer/` 解压到你的 `config/custom_components/` 目录。
3. 重启 Home Assistant。

---

## 🔧 配置

**1. 找到打印机的 IP 地址** —— 在路由器 DHCP 列表查看，或从打印机打印网络状态页。

**2. 添加集成**

进入 **设置 → 设备与服务 → 添加集成** → 搜索 **Epson Printer**。
也可点击：[![添加集成](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=epson_printer)

添加时支持局域网自动发现（mDNS），也可在发现列表中选择「手动输入 IP」。

**3. 填写配置**

| 字段 | 默认值 | 说明 |
|-------|---------|-------------|
| **主机（Host）** | — | 打印机 IP 地址（如 `192.168.1.100`） |
| **名称（Name）** | `Epson Printer` | 显示名称 |
| **协议（Scheme）** | `http` | `http` 或 `https`（失败自动回退） |
| **端口（Port）** | `80` | Web 管理页端口 |

集成会自动探测正确的 URL 协议（HTTP/HTTPS 自动回退）。

**4. 选项（添加后调整）**

进入 **设置 → 设备与服务 → Epson Printer → 配置**，可调整：

| 选项 | 默认值 | 说明 |
|-------|---------|-------------|
| **轮询间隔** | `5` | **在线时**的刷新间隔（分钟，可配 1–60）；**离线时自动按此值的 2 倍探测**，且只查状态页 |
| **页数统计** | 关闭 | 页数 / 功能计数 / 按尺寸 / 按语言。**只有带维护页的机型才有数据**（XP-243/245/247 系列没有） |
| **IPP 传感器与动作** | 关闭 | `ipp_*` 传感器与 `ipp_print_file` 动作。**只有提供 IPP 服务的机型才有数据**（需 631 端口） |
| **诊断类传感器** | 关闭 | 固件版本、维护箱、扫描器、首印日期、纸盒类型（多数机型为空） |
| **维护动作** | 开启 | `clean_printhead` / `nozzle_check` / `initialize`（走 RAW 9100） |
| **转换 Office 文档** | 关闭 | 开启后可用 `print` 服务打印 Word/Excel（需安装 LibreOffice） |
| **LibreOffice 路径** | `soffice` | LibreOffice 可执行文件路径（不在 PATH 时填绝对路径） |

> **始终开启**：`connection_status`、`print_status`、四色墨量、`printer_status`（打印机状态原文）、序列号、MAC 地址、Epson Connect 状态 —— 这些所有受支持机型都能上报。
> 关掉的开关不会创建对应实体、也不会注册对应动作，界面上不会出现点了没反应的按钮。

---

## 📊 传感器

### 打印状态（sensor，默认启用）

| 实体键 | 状态 | 说明 |
|-----------|------|------|
| `print_status` | `空闲` / `打印中` / `错误` / `离线` | 打印机**当前在做什么**，采值走 HTTP 状态页，归一化成固定枚举 —— 自动化可直接判断「是否在打印」，不用去匹配 `Available.` 这种机型相关原文 |

属性：`raw_status` = HTTP 原文（如 `Available.`）。

### 刷新按钮（button，默认启用）

| 实体键 | 说明 |
|-----------|------|
| `refresh` | 立即轮询一次打印机，不用等下一个轮询周期 |

### IP 地址（sensor，默认启用）

| 实体键 | 说明 |
|-----------|------|
| `ip_address` | 打印机地址，来自配置项本身，**始终有值**（打印机离线也在）；属性 `url` 是完整的网页地址 |

> 想点一下就打开打印机网页：进**设备页**，右上角有「访问」链接 —— 那是 `configuration_url`，指向 `http://<IP>/`。
> 传感器本身在 HA 里不可点击，所以「访问」入口放在设备页；`ip_address` 负责让地址可见、可复制。

### 连接状态（sensor，默认启用）

| 实体键 | 状态 | 说明 |
|-----------|------|------|
| `connection_status` | `在线` / `离线` | 上次轮询是否连上打印机。离线时其它实体仍显示最后一次的数值 |

属性（离线排查用）：

| 属性 | 含义 |
|---|---|
| `last_success` | 最后一次**成功读到数据**的时间 |
| `last_online` | 最后一次**转入在线**（上线）的时间 |
| `last_offline` | 最后一次**转入离线**的时间 —— 离线期间一直保留，重启 HA 也不会被覆盖 |

### 墨水传感器（4，默认启用）

| 实体键 | 单位 | 说明 |
|-----------|------|------|
| `ink_k` | % | 黑色墨量 |
| `ink_c` | % | 青色墨量 |
| `ink_m` | % | 品红墨量 |
| `ink_y` | % | 黄色墨量 |

### 打印页数传感器（5，需开启「页数统计」开关）

| 实体键 | 单位 | 状态类 | 默认 |
|-----------|------|-------------|------|
| `pages_total` | pages | total_increasing | 启用 |
| `pages_bw` | pages | total_increasing | 禁用 |
| `pages_color` | pages | total_increasing | 禁用 |
| `pages_duplex` | pages | total_increasing | 禁用 |
| `pages_simplex` | pages | total_increasing | 禁用 |

> ⚠️ 只有**带维护页**的机型才有这些数据。XP-243/245/247 系列没有维护页，开启开关也只会得到 `unknown`。

### 分页统计传感器（15+，需开启「页数统计」开关）

- **按功能（10）**：`function_bw_print`、`function_color_print`、`function_bw_copy`、`function_color_copy`、`function_bw_scan`、`function_color_scan`、`function_bw_fax`、`function_color_fax`、`function_bw_other`、`function_color_other`
- **按尺寸（动态）**：`pages_size_*`（如 `pages_size_A4`，按打印机实际报告）
- **按打印语言（动态）**：`pages_language_*`（按打印机实际报告）

### 状态与诊断传感器

| 实体键 | 类别 | 默认 | 分组 |
|-----------|--------------|------|------|
| `printer_status` | 诊断 | 启用 | 常开（HTTP 原文） |
| `serial` | 诊断 | 启用 | 常开 |
| `mac_address` | 诊断 | 启用 | 常开 |
| `epson_connect_status` | 诊断 | 启用 | 常开 |
| `firmware` | 诊断 | 禁用 | 需开启「诊断类传感器」 |
| `scanner_status` | 诊断 | 禁用 | 需开启「诊断类传感器」 |
| `maintenance_box` | 诊断（%） | 禁用 | 需开启「诊断类传感器」 |
| `first_print_date` | 诊断（日期） | 禁用 | 需开启「诊断类传感器」 |

### IPP 传感器（7，需开启「IPP」开关）

| 实体键 | 默认 | 说明 |
|-----------|---------|-------------|
| `ipp_state` | 启用 | 打印机状态（idle/printing/stopped） |
| `ipp_accepting_jobs` | 启用 | 是否接受新任务 |
| `ipp_uptime` | 启用 | 打印机开机时长（秒） |
| `ipp_queued_jobs` | 启用 | 队列任务数 |
| `ipp_state_reason` | 禁用 | IPP 状态详细原因 |
| `ipp_model` | 禁用 | IPP make-and-model 字符串 |
| `ipp_pages_per_minute` | 禁用 | IPP 报告的打印速度 |

### 纸张来源传感器（2，默认禁用）

| 实体键 | 说明 |
|-----------|-------------|
| `paper_source_size` | 当前纸张尺寸 |
| `paper_source_type` | 当前纸张类型 |

> ⚠️ 并非所有打印机都返回全部 IPP 属性。缺失属性显示为 `unknown`，属正常现象。
> 打印机离线时 IPP 实时类实体（状态、队列、开机时长等）不显示过期数值，仅 `ipp_state` 显示 `offline`。

---

## 🛠️ 服务

### 统一打印服务 `epson_printer.print`（推荐）

一个服务搞定所有打印，内部按内容**智能路由**。无需在「目标」中选择设备或实体，系统会自动定位打印机：

| 内容 | 路由通道 |
|------|----------|
| 纯文本 | RAW 9100（端口 9100） |
| PDF / 图片（jpg/png/bmp/tiff） | IPP 631（支持格式协商与任务状态） |
| Office 文档（doc/docx/xls/xlsx/ppt/pptx/odt…） | LibreOffice 转 PDF → IPP 631（需开启「转换 Office 文档」） |

**字段说明**

| 字段 | 必填 | 说明 |
|------|------|------|
| `content` | ✅ | 文本内容，或**文件路径**（如 `/config/www/report.pdf`） |
| `content_type` | — | `auto`（默认，自动判别）/ `text`（强制文本）/ `file`（强制按文件路径处理） |
| `job_name` | — | 打印任务名称（IPP 可见） |
| `entry_id` | — | 指定打印机（多台时；单台可省略） |
| `host` | — | 按 IP 指定打印机（与 `entry_id` 二选一） |

**示例（开发者工具 → 服务）**

```yaml
# 打印文本
action: epson_printer.print
data:
  content: "Hello from Home Assistant!"
```

```yaml
# 打印 PDF 文件
action: epson_printer.print
data:
  content: "/config/www/report.pdf"
  content_type: "file"
  job_name: "Monthly Report"
```

```yaml
# 打印 Excel（需先在"配置"中开启"转换 Office 文档"并安装 LibreOffice）
action: epson_printer.print
data:
  content: "/config/www/budget.xlsx"
```

```yaml
# 多台打印机时指定其中一台（按 IP）
action: epson_printer.print
data:
  content: "打印测试"
  host: "192.168.3.200"
```

### 其他服务（保留，供高级用法）

| 服务 | 说明 | 字段 |
|------|------|------|
| `print_text` | 经 RAW 9100 打印文本 | `text`（必填） |
| `print_file` | 经 RAW 9100 打印文件 | `filepath`（必填） |
| `ipp_print_file` | 经 IPP 631 打印文件（支持 JPEG/PNG/PDF/TIFF/BMP） | `file_path`、`job_name` |
| `clean_printhead` | 清洗打印头 | `deep`（布尔，默认 false） |
| `nozzle_check` | 打印喷嘴检查图案 | — |
| `initialize` | 发送 `ESC @` 复位打印机 | — |

> RAW 端口（9100）需从 Home Assistant 服务器可达。部分打印机需在设置中开启 RAW 打印。

---

## 🔄 数据更新

协调器在每个轮询间隔并行抓取三个数据源：

| 数据源 | 协议 | 内容 |
|--------|----------|------|
| 维护页 | HTTP/HTTPS（aiohttp） | 打印页数、首次打印日期 |
| 产品状态页 | HTTP/HTTPS（aiohttp） | 墨水量、状态、固件、序列号 |
| IPP 打印机属性 | IPP over TCP（executor） | 状态、运行时间、任务数、速度 |

轮询间隔可在**选项 → 轮询间隔**中配置（分钟，默认 5，可设 1–60）。离线时自动按该值的 **2 倍**只探测状态页，避免对关机的打印机反复发请求。
首次抓取会自动将打印机界面语言设为英文以保证解析稳定。

---

## 🔍 故障排查

**需要提交问题 / 查看内部状态**

集成页 → 该打印机条目 → 「下载诊断信息」，里面包含：

- `network`：**IP 地址**、端口、协议、完整 URL、IPP / RAW 端口
- `entry`：配置项（序列号、MAC、IPP UUID 已脱敏）
- `state`：在线状态、最后一次成功时间、当前轮询间隔
- `product` / `maintenance` / `ipp`：解析出的原始数据（身份类字段已脱敏）

> 诊断里**保留 IP 地址**，方便复现连接问题；序列号、MAC、IPP 标识仍然打码。

**配置流程提示「无法连接打印机」**

- 确认打印机 IP 正确且可连通（`ping`）。
- 确认打印机 Web 界面可访问：`http://打印机IP/`。
- 若打印机使用自签名证书，尝试选择 `https`。

**实体显示 `unavailable`**

- **打印机离线**：不会发生 —— 离线时实体保持可用并显示最后一次的数值，只有「连接状态」实体变为 `离线`。若确实看到 `unavailable`，说明集成未加载（查看日志）。
- **IPP 实体**：打印机可能不支持全部 IPP 属性，属正常（显示 `unknown`）—— 仅 `ipp_state` 和 `ipp_accepting_jobs` 有保障。
- **`first_print_date`**：部分打印机不上报，多数机型默认禁用。

**墨水量不更新**

- 部分爱普生打印机仅在打印任务后才刷新墨水量，可先打印一页试试。

**打印服务无响应（RAW 端口）**

- 确认打印机网络设置中已开启 RAW 端口 9100。
- 检查 HA 服务器与打印机之间的防火墙规则。

**Office 文档打印失败**

- 确认已在集成「配置」中开启「转换 Office 文档」。
- 确认 HA 主机已安装 LibreOffice，且 `soffice` 在 PATH 中（或用 `soffice_path` 指定绝对路径）。

---

## 📜 更新日志

### v0.4.0（2026-12-11）
- **离线不再变成「不可用」**：轮询失败不再抛出 `UpdateFailed`，实体保持可用并显示最后一次成功读取的数值（墨量、页数、序列号等），日志不再刷错误
- 新增 **`connection_status` 连接状态实体**（`在线`/`离线`，属性 `last_success` 记录最后成功读取时间）
- 新增 **`.storage` 最后值缓存**：HA 重启时打印机正好离线，也能恢复上次的墨量等数值
- 新增 **首次上线自动补齐实体**：启动时打印机离线导致机型相关实体未能创建，恢复在线后自动重载一次
- `ipp_state` 离线时显示 `offline`；IPP 实时类数值（队列、开机时长等）离线时不显示过期值
- 缺失数值由 `unavailable` 改为 `unknown`，避免实体从仪表盘/自动化中消失

### v0.3.1（2026-07-11）
- 补全 **中文文档（README）** 与 **HA 界面中文翻译**（配置流程、传感器名称、服务名均中文化）
- 修复传感器 `serial` / `mac_address` / `paper_source_size` / `paper_source_type` 因硬编码英文名导致中文翻译不生效的问题
- 补全 `en.json` 缺失的 `serial` / `mac_address` / `maintenance_box` / `scanner_status` / `paper_source_*` 翻译键

### v0.3.0
- 新增统一打印服务 `print`，智能路由：文本→RAW 9100、PDF/图片→IPP 631、Office→LibreOffice 转 PDF→IPP
- 新增 Office（Word/Excel 等）转 PDF 打印选项（需 LibreOffice）
- 修复传感器因 `KEY_PAPER_SOURCE` 漏导入导致的 `NameError`（此前 0 实体）
- 采用官方爱普生品牌图标（`brand/icon.png`、`brand/logo.png`）

---

## 🔗 相关链接

- [爱普生打印支持](https://epson.com/support)
- [Home Assistant IPP 集成](https://www.home-assistant.io/integrations/ipp/)
- [ha-epson-ecotank-stats](https://github.com/wwerther/ha-epson-ecotank-stats)（上游灵感）

---

## 📜 许可证

MIT

---

## 💝 赞助

如果这个集成帮到了你，欢迎请我喝杯咖啡 ☕

| 微信支付 | 支付宝 |
|:--------:|:------:|
| ![微信](sponsor/wechat.jpg) | ![支付宝](sponsor/alipay.jpg) |

---

<a name="english"></a>
# English

## 📋 Features

- **🖨️ Ink levels** — Black / Cyan / Magenta / Yellow percentages
- **📄 Page counters** — Total, B&W, color, duplex, simplex, plus breakdowns by function (print/copy/scan/fax), by paper size, and by print language
- **✅ Printer status** — Epson Connect status, firmware version, serial, MAC, model, maintenance-box life, scanner status
- **📅 First print date** — (if supported by printer; unavailable otherwise)
- **🔌 IPP monitoring** — Real-time printer state, uptime, queued jobs, accepting jobs, pages per minute (if supported by printer)
- **🛠️ Printer control** — Unified `print` service (smart routing) + maintenance services (text/file print, Office→PDF, clean printhead, nozzle check)
- **⏱️ Adaptive polling** — online: the configured interval (default 5 min, min 30 s) with a **full** poll; offline: automatically slowed to **10 min** and only the status page is probed (no maintenance page, no IPP) — the interval switches back the moment the printer answers
- **📴 Offline friendly** — When the printer is off / asleep / off the network, nothing turns `unavailable` and no errors are logged: every entity keeps the last values it read (ink, counters, ...) and a single connection-status entity switches from Online to Offline
- **🔍 Auto discovery** — mDNS / zeroconf LAN discovery, or manual IP entry
- **🎨 Official brand icons** — Epson official `brand/icon.png` and `brand/logo.png`

## ✅ Supported Printers

Any Epson printer with a **built-in web server** (most EcoTank, WorkForce, Expression models). Consumer printers may not expose every IPP attribute; missing ones fall back to `unknown` gracefully.

## 📴 Offline behaviour

The printer is not an always-on device, so "offline" is treated as a normal state:

- All entities stay **available** and keep showing the **last successfully read values** (ink levels, page counters, serial, ...).
- `sensor.<printer>_connection_status` switches from `Online` to `Offline`; its `last_success` attribute tells you when the values were read.
- `ipp_state` reports `offline` (never a stale `idle`).
- Logging: one `info` line on the transition to offline, then silence — no `error` / `UpdateFailed` spam.
- A last-known-value cache in `.storage` restores ink levels when Home Assistant restarts while the printer is off, and the entry reloads once when the printer first answers so model-specific entities get created.

## ⚙️ Installation

### HACS (recommended)
1. Install [HACS](https://hacs.xyz/). 2. **HACS → Integrations → Three-dot menu → Custom repositories**. 3. Add `https://github.com/C3H3-AI/ha-epson-printer`, category **Integration**. 4. Install & restart.

### Manual
Extract `custom_components/epson_printer/` into `config/custom_components/`, then restart.

## 🔧 Configuration

Add **Epson Printer** from **Settings → Devices & Services**. mDNS auto-discovery is supported; you can also enter the IP manually. Options (post-setup): polling interval (default 300 s, min 30), "Convert Office documents" (off; requires LibreOffice), and LibreOffice path.

## 📊 Sensors

- **Print status (sensor, enabled)**: `print_status` — `idle` / `printing` / `error` / `offline`, scraped over HTTP and normalised so automations need no string matching; `raw_status` attribute holds the original text
- **Refresh (button, enabled)**: `refresh` — poll the printer immediately instead of waiting for the next interval
- **IP address (sensor, enabled)**: `ip_address` — always available (it comes from the config entry); the `url` attribute holds the full web UI URL. The device page carries the clickable "visit" link via `configuration_url`
- **Connection status (sensor, enabled)**: `connection_status` — `Online` / `Offline` (all other entities keep their last values while offline); `last_success` / `last_online` / `last_offline` attributes hold the timestamps
- **Ink (4, enabled)**: `ink_k`, `ink_c`, `ink_m`, `ink_y`
- **Page counters (5, needs the "page counters" switch)**: `pages_total` (enabled), `pages_bw` / `pages_color` / `pages_duplex` / `pages_simplex` (disabled)
- **Page breakdown (15+, needs the "page counters" switch)**: by function (10: `function_*`), by size (`pages_size_*`), by language (`pages_language_*`)
- **Always on**: `printer_status`, `serial`, `mac_address`, `epson_connect_status`
- **Optional diagnostics (needs the "diagnostics" switch)**: `firmware`, `scanner_status`, `maintenance_box`, `first_print_date`
- **IPP (7, needs the "IPP" switch)**: `ipp_state`, `ipp_accepting_jobs`, `ipp_uptime`, `ipp_queued_jobs` (enabled); `ipp_state_reason`, `ipp_model`, `ipp_pages_per_minute` (disabled)
- **Paper source (2, needs the "diagnostics" switch)**: `paper_source_size`, `paper_source_type`

## 🛠️ Services

### Unified `epson_printer.print` (recommended)

One service for all printing with smart routing. No target device/entity selection needed — the system auto-detects your printer:

| Content | Channel |
|---------|---------|
| Plain text | RAW 9100 (port 9100) |
| PDF / image (jpg/png/bmp/tiff) | IPP 631 |
| Office (doc/docx/xls/xlsx/ppt/pptx/odt…) | LibreOffice → PDF → IPP 631 (requires "Convert Office documents") |

**Fields**: `content` (text or file path, required), `content_type` (`auto` default / `text` / `file`), `job_name` (optional), `entry_id` / `host` (target a specific printer; omit if single).

```yaml
action: epson_printer.print
data:
  content: "Hello from Home Assistant!"
```

### Other services
`print_text` (RAW text), `print_file` (RAW file), `ipp_print_file` (IPP file), `clean_printhead` (`deep` bool), `nozzle_check`, `initialize` (ESC @ reset).

## 🔍 Troubleshooting

- **"Cannot connect"**: verify IP reachability, web UI access, try `https` for self-signed certs.
- **Entities `unavailable`**: should no longer happen while the printer is merely offline — entities keep their last values and `connection_status` goes `Offline`. If you still see `unavailable`, the integration itself is not loaded (check the log). Unsupported IPP attributes now show `unknown`.
- **Ink not updating**: some printers refresh only after a print job.
- **RAW unresponsive**: enable port 9100 and check firewall.
- **Office print fails**: enable "Convert Office documents" and ensure LibreOffice is installed.

## 📜 Changelog

### v0.3.1 (2026-07-11)
- Added Chinese README and full HA UI Chinese translations (config flow, sensor names, service names)
- Fixed `serial` / `mac_address` / `paper_source_size` / `paper_source_type` not translating due to hardcoded English names
- Added missing `en.json` translation keys

### v0.3.0
- Unified `print` service with smart routing (text→RAW, PDF/image→IPP, Office→LibreOffice→PDF→IPP)
- Office (Word/Excel) to PDF printing option
- Fixed `KEY_PAPER_SOURCE` NameError (0 entities)
- Official Epson brand icons

## 📜 License

MIT

[releases-shield]: https://img.shields.io/github/v/release/C3H3-AI/ha-epson-printer?style=flat-square
[releases]: https://github.com/C3H3-AI/ha-epson-printer/releases
[commits-shield]: https://img.shields.io/github/last-commit/C3H3-AI/ha-epson-printer?style=flat-square
[commits]: https://github.com/C3H3-AI/ha-epson-printer/commits/main
[license-shield]: https://img.shields.io/github/license/C3H3-AI/ha-epson-printer?style=flat-square
[license]: https://github.com/C3H3-AI/ha-epson-printer/blob/main/LICENSE
[hacs-badge]: https://img.shields.io/badge/HACS-Custom-41BDF5.svg?style=flat-square
[hacs]: https://hacs.xyz/
[ha-badge]: https://img.shields.io/badge/Home%20Assistant-2024.1+-blue.svg?style=flat-square
[ha]: https://www.home-assistant.io/
