# PyCubeMX — STM32 图形化引脚/外设配置工具（Python 复刻版 MVP）

用 Python + tkinter 复刻 STM32CubeMX 的核心图形化配置流程：**选芯片 → 看封装引脚图 → 右键分配信号 → 配外设参数 → 导出 `.ioc`**。
导出的 `.ioc` 已实测能被 STM32CubeMX 6.3.0 正常加载（日志 `setPackage(STM32F103C8Tx,LQFP48)`），后续生成代码交给 CubeMX。

> 只读取 ST 的 XML 数据库，不包含 ST 的任何代码或模板，不涉及 ST 许可问题。

## GitHub

仓库：https://github.com/feelingkeep997/pycubemx
exe 直链：https://github.com/feelingkeep997/pycubemx/raw/main/dist/PyCubeMX.exe

## 下载 / 运行

| 方式 | 命令 |
|---|---|
| 直接跑打包好的 exe | 双击 `dist/PyCubeMX.exe`（12.6 MB，单文件，免安装） |
| 源码运行 | `C:\python\python.exe run.pyw`（需要 Python 3.10+ 带 tkinter） |
| 自检 | `dist/PyCubeMX.exe --selftest` |

首次启动默认读取 `D:\Stm32CubeMX\db\mcu`，没有的话点工具栏「更改…」选 CubeMX 安装目录下的 `db\mcu`。

## 功能

| 模块 | 做了什么 |
|---|---|
| 芯片选择 | 系列 → 子系列 → 型号三级下拉，覆盖数据库里 18 个系列 1298 颗芯片 |
| Pinout 引脚图 | 按封装画 QFP/QFN 四边、SO/DIP 两边，电源脚红色、未分配黄色、GPIO 绿、外设复用蓝、时钟橙、系统黄；悬停显示可用信号；单击选中、右键分配；缩放 / 适应窗口 |
| 引脚分配 | GPIO 五种模式（Input / Output / Analog / EXTI / EventOut，按该脚的 IOModes 过滤）+ 该脚所有复用信号（USART1_TX、I2C1_SCL、SPI1_SCK…） |
| GPIO 参数 | 标签、上下拉、速度、输出电平、EXTI 触发沿 |
| 外设参数 | 左侧树按 Analog / Connectivity / Security / System / Timers 分组；选中后右侧自动列出该外设 `_Modes.xml` 里的 Basic Parameters（下拉 / 输入框），例如 USART 的波特率、字长、停止位、校验 |
| 时钟 | HSE 开关与频率、SYSCLK / HCLK / APB1 / APB2；F1 会提示 APB1 ≤ 36 MHz |
| 工程字段 | 工程名、生成路径、工具链（Makefile / STM32CubeIDE / MDK-ARM / EWARM） |
| 文件 | 新建 / 打开已有 `.ioc`（读回引脚与参数）/ 保存 / 一键丢给 CubeMX 打开 / 导出 Markdown 引脚表 |

## 操作流程

1. 顶部选型号（默认 STM32F103C8Tx）
2. 中间引脚图上 **右键** 某个引脚 → 选 `GPIO_Output` 或 `USART1_TX` 之类
3. 左侧树点 `USART1` → 右侧「外设参数」改波特率
4. 右侧「时钟」「工程」按需填
5. 「保存 .ioc」→ 「在 CubeMX 中打开」→ 在 CubeMX 里点 Generate Code

## 目录

```
pycubemx/
├── run.pyw                 入口（无控制台窗口）
├── build.bat               一键打包 + 自检
├── dist/PyCubeMX.exe       打包产物
├── docs/screenshot.png     界面截图
├── tests/smoke_model.py    模型层冒烟测试（无 GUI）
└── pycubemx/
    ├── mcudb.py            解析 db/mcu/*.xml：Mcu / Pin / Signal / IP / RefParameter
    ├── project.py          工程模型 + .ioc 读写
    └── gui.py              tkinter 界面 + Pinout 画布
```

## 已知边界（MVP）

- 不做时钟树求解、引脚冲突仲裁、中间件（FreeRTOS/FATFS）参数联动、外设 Mode 之间的条件依赖——这些写进 `.ioc` 后由 CubeMX 接管
- 带条件的 `RefParameter` 不显示，只显示 Basic Parameters
- BGA / WLCSP 封装按网格平铺，不按真实焊球位置画
- 中断优先级、DMA 请求映射没有 UI

## 重新打包

```bash
cd C:/Users/997997/Desktop/pro/cube/pycubemx
build.bat
```
依赖：`C:\python\python.exe`（3.14，含 tkinter）、`pip install pyinstaller`
