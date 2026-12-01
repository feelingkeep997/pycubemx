"""工程模型 + .ioc 读写（输出可直接被 STM32CubeMX 打开）"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass, field

from .mcudb import Mcu, Pin

IOC_VERSION = "6"
MX_VERSION = "6.3.0"

GPIO_MODE_MAP = {
    # our mode            -> (.ioc Signal, 参数名, 默认模式值)
    "GPIO_Input":    ("GPIO_Input",    "GPIO_ModeDefaultInput",    "GPIO_MODE_INPUT"),
    "GPIO_Output":   ("GPIO_Output",   "GPIO_ModeDefaultOutputPP", "GPIO_MODE_OUTPUT_PP"),
    "GPIO_Analog":   ("GPIO_Analog",   "GPIO_ModeDefaultAnalog",   "GPIO_MODE_ANALOG"),
    "GPIO_EventOut": ("GPIO_EventOut", "GPIO_ModeDefaultEVT",      "GPIO_MODE_EVT_RISING"),
}
PULL_OPTIONS = ["GPIO_NOPULL", "GPIO_PULLUP", "GPIO_PULLDOWN"]
SPEED_OPTIONS = ["GPIO_SPEED_FREQ_LOW", "GPIO_SPEED_FREQ_MEDIUM", "GPIO_SPEED_FREQ_HIGH", "GPIO_SPEED_FREQ_VERY_HIGH"]
EXTI_OPTIONS = [
    ("上升沿", "GPIO_MODE_IT_RISING"), ("下降沿", "GPIO_MODE_IT_FALLING"), ("双边沿", "GPIO_MODE_IT_RISING_FALLING"),
    ("事件-上升沿", "GPIO_MODE_EVT_RISING"), ("事件-下降沿", "GPIO_MODE_EVT_FALLING"),
]
EXTI_VALUES = [v for _, v in EXTI_OPTIONS]

# 外设信号 -> 引脚 Mode 名（CubeMX 的 .ioc 里 PA9.Mode=Asynchronous）
PIN_MODE_HINTS = [
    (r"^U(S)?ART\d+_(TX|RX|CK|CTS|RTS)$", "Asynchronous"),
    (r"^UART\d+_(TX|RX)$", "Asynchronous"),
    (r"^I2C\d+_(SCL|SDA|SMBA)$", "I2C"),
    (r"^SPI\d+_(SCK|MISO|MOSI|NSS)$", "Full_Duplex_Master"),
    (r"^RCC_OSC_IN$", "HSE-External-Oscillator"),
]

# 系统类 IP，不作为"可配置外设"列在左侧
SYSTEM_IPS = {"SYS", "NVIC", "RCC", "GPIO", "DMA", "DMA2D"}

CATEGORY = [
    (r"^(U(S)?ART|LPUART|SPI|I2C|CAN|USB|ETH|SDMMC|FDCAN|QUADSPI|SAI)", "Connectivity"),
    (r"^(TIM|LPTIM|RTC|WWDG|IWDG)", "Timers"),
    (r"^(ADC|DAC|COMP|OPAMP|VREFBUF|TSC)", "Analog"),
    (r"^(CRC|CRYP|HASH|RNG|AES|GTZC|FMC|DDR|IWDG)", "Security"),
]


def ip_category(ip_name: str) -> str:
    for pat, cat in CATEGORY:
        if re.match(pat, ip_name):
            return cat
    return "System"


def signal_owner(signal: str) -> str:
    """USART1_TX -> USART1 ; RCC_OSC_IN -> RCC ; SYS_JTMS-SWDIO -> SYS ; ADC1_IN0 -> ADC1"""
    m = re.match(r"^([A-Z]+[A-Z0-9_]*?)(?:_\d+)?_", signal)
    if not m:
        return signal
    head = m.group(1)
    # USART1_TX: 第一个下划线前的整段就是实例名
    return signal.split("_", 1)[0]


@dataclass
class PinAssign:
    signal: str = ""            # GPIO_Output / USART1_TX
    mode: str = ""              # 引脚 Mode（Asynchronous / I2C / HSE-...）
    gpio_mode: str = ""         # GPIO_MODE_OUTPUT_PP ...
    pull: str = "GPIO_NOPULL"
    speed: str = "GPIO_SPEED_FREQ_LOW"
    level: str = "GPIO_PIN_RESET"
    label: str = ""
    exti: str = "GPIO_MODE_IT_FALLING"

    @property
    def is_gpio(self) -> bool:
        return self.signal.startswith("GPIO")


@dataclass
class Project:
    mcu: Mcu
    pins: dict[str, PinAssign] = field(default_factory=dict)        # pin name -> assign
    ip_params: dict[str, dict[str, str]] = field(default_factory=dict)  # instance -> {param: value}
    ip_modes: dict[str, str] = field(default_factory=dict)          # instance -> mode
    clock: dict[str, str] = field(default_factory=lambda: {
        "HSE": "off", "HSE_VALUE": "8000000", "SYSCLK": "72000000",
        "HCLK": "72000000", "APB1": "36000000", "APB2": "72000000",
    })
    proj: dict[str, str] = field(default_factory=lambda: {
        "ProjectName": "pycubemx_demo", "ProjectPath": "", "Toolchain": "Makefile",
        "ProjectFileName": "pycubemx_demo.ioc",
    })

    # ---------------- 模型操作 ----------------
    def assign(self, pin: Pin, mode_key: str) -> None:
        """mode_key: GPIO_Input/GPIO_Output/GPIO_Analog/GPIO_EventOut/GPIO_EXTI 或 外设信号名"""
        a = PinAssign()
        if mode_key == "GPIO_EXTI":
            n = pin.pin_number() or 0
            a.signal = f"GPIO_EXTI{n}"
            a.gpio_mode = "GPIO_MODE_IT_FALLING"
        elif mode_key in GPIO_MODE_MAP:
            sig, _, default = GPIO_MODE_MAP[mode_key]
            a.signal = sig
            a.gpio_mode = default
        else:
            a.signal = mode_key
            for pat, hint in PIN_MODE_HINTS:
                if re.match(pat, mode_key):
                    a.mode = hint
                    break
        self.pins[pin.name] = a
        # USART/UART 默认虚拟模式
        owner = signal_owner(mode_key)
        if re.match(r"^U(S)?ART\d+$", owner):
            self.ip_params.setdefault(owner, {})["VirtualMode"] = "VM_ASYNC"
            self.ip_modes.setdefault(owner, "Asynchronous")

    def unassign(self, pin_name: str) -> None:
        self.pins.pop(pin_name, None)

    def used_ips(self) -> list[str]:
        used = set()
        for a in self.pins.values():
            if not a.is_gpio:
                used.add(signal_owner(a.signal))
        for ip in self.ip_params:
            used.add(ip)
        used |= {"RCC", "SYS", "NVIC"}
        return sorted(used)

    # ---------------- 写 .ioc ----------------
    @staticmethod
    def esc(v: str) -> str:
        v = str(v).replace("\\", "\\\\")
        for ch in ":=#!":
            v = v.replace(ch, "\\" + ch)
        if v.startswith(" "):
            v = "\\" + v
        return v

    def to_ioc(self) -> str:
        m = self.mcu
        L: list[str] = []
        L.append("#MicroXplorer Configuration settings - do not modify")
        L.append(f"File.Version={IOC_VERSION}")
        L.append("KeepUserPlacement=false")
        L.append(f"Mcu.Family={m.family}")
        ips = self.used_ips()
        for i, ip in enumerate(ips):
            L.append(f"Mcu.IP{i}={ip}")
        L.append(f"Mcu.IPNb={len(ips)}")
        L.append(f"Mcu.Name={m.ref_name}")
        L.append(f"Mcu.Package={m.package}")
        pin_names = sorted(self.pins.keys(), key=self._pin_sort_key)
        for i, p in enumerate(pin_names):
            L.append(f"Mcu.Pin{i}={p}")
        L.append(f"Mcu.PinsNb={len(pin_names)}")
        L.append("Mcu.ThirdPartyNb=0")
        L.append("Mcu.UserConstants=")
        L.append(f"Mcu.UserName={m.user_name}")
        L.append(f"MxCube.Version={MX_VERSION}")
        L.append("MxDb.Version=DB.6.0.30")
        L.append("")

        # NVIC / SYS
        self._emit_nvic(L, ips)
        # 引脚
        for p in pin_names:
            self._emit_pin(L, p)
        L.append("PinOutPanel.RotationAngle=0")
        L.append("ProjectManager.AskForMcu=true")
        L.append("ProjectManager.BackupPrevFi=false")
        L.append(f"ProjectManager.ProjectFileName={self.proj.get('ProjectFileName', 'project.ioc')}")
        L.append(f"ProjectManager.ProjectName={self.proj.get('ProjectName', 'project')}")
        if self.proj.get("ProjectPath"):
            L.append(f"ProjectManager.ProjectPath={self.esc(self.proj['ProjectPath'])}")
        tc = self.proj.get("Toolchain", "Makefile")
        L.append(f"ProjectManager.ToolChain={tc}")
        L.append(f"ProjectManager.UnderRoot={str(self.proj.get('UnderRoot', 'true')).lower()}")
        L.append("")
        # 时钟
        self._emit_clock(L, ips)
        # 外设参数
        for ip in ips:
            self._emit_ip(L, ip)
        L.append("board=custom")
        L.append("isbaremetal=true")
        return "\n".join(L) + "\n"

    @staticmethod
    def _pin_sort_key(name: str):
        mm = re.match(r"^P([A-Z])(\d+)", name)
        if mm:
            return (0, mm.group(1), int(mm.group(2)))
        return (1, name, 0)

    def _emit_nvic(self, L: list[str], ips: list[str]) -> None:
        L.append("NVIC.BusFault_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:false")
        L.append("NVIC.DebugMonitor_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:false")
        L.append("NVIC.HardFault_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:false")
        L.append("NVIC.MemoryManagement_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:false")
        L.append("NVIC.NonMaskableInt_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:false")
        L.append("NVIC.PendSV_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:false")
        L.append("NVIC.PriorityGroup=NVIC_PRIORITYGROUP_4")
        L.append("NVIC.SVCall_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:false")
        L.append("NVIC.SysTick_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:true")
        L.append("NVIC.UsageFault_IRQn=true \\:0 \\:0 \\:false \\:false \\:true \\:false \\:false")
        for ip in ips:
            if ip in ("RCC", "SYS", "NVIC", "GPIO", "DMA"):
                continue
            if re.match(r"^(U(S)?ART|TIM|I2C|SPI|ADC|CAN|USB|RTC|IWDG|WWDG|LPTIM|FDCAN|ETH|SDMMC|DMA2D)\d*$", ip):
                L.append(f"NVIC.{ip}_IRQn=true \\:0 \\:0 \\:true \\:true \\:true \\:true \\:true")
        L.append("")
        L.append("SYS.VS_Systick.Mode=SysTick")
        L.append("SYS.VS_Systick.Signal=SYS_VS_Systick")
        L.append("")

    def _emit_pin(self, L: list[str], name: str) -> None:
        a = self.pins[name]
        n = self.esc(name)
        if a.is_gpio:
            plist = ["GPIO_PuPd", "GPIO_Label"]
            if a.signal == "GPIO_Output":
                plist = ["PinState", "GPIO_Speed", "GPIO_PuPd", "GPIO_Label", "GPIO_ModeDefaultOutputPP"]
            elif a.signal == "GPIO_Input":
                plist.append("GPIO_ModeDefaultInput")
            elif a.signal == "GPIO_Analog":
                plist = ["GPIO_PuPd", "GPIO_Label", "GPIO_ModeDefaultAnalog"]
            elif a.signal.startswith("GPIO_EXTI"):
                plist = ["GPIO_PuPd", "GPIO_Label", "GPIO_ModeDefaultEXTI"]
            elif a.signal == "GPIO_EventOut":
                plist.append("GPIO_ModeDefaultEVT")
            L.append(f"{n}.GPIOParameters={','.join(plist)}")
            if a.label:
                L.append(f"{n}.GPIO_Label={self.esc(a.label)}")
            if "GPIO_ModeDefaultOutputPP" in plist:
                L.append(f"{n}.GPIO_ModeDefaultOutputPP={a.gpio_mode}")
            elif "GPIO_ModeDefaultInput" in plist:
                L.append(f"{n}.GPIO_ModeDefaultInput={a.gpio_mode}")
            elif "GPIO_ModeDefaultAnalog" in plist:
                L.append(f"{n}.GPIO_ModeDefaultAnalog={a.gpio_mode}")
            elif "GPIO_ModeDefaultEXTI" in plist:
                L.append(f"{n}.GPIO_ModeDefaultEXTI={a.exti or a.gpio_mode}")
            elif "GPIO_ModeDefaultEVT" in plist:
                L.append(f"{n}.GPIO_ModeDefaultEVT={a.gpio_mode}")
            L.append(f"{n}.GPIO_PuPd={a.pull}")
            if "GPIO_Speed" in plist:
                L.append(f"{n}.GPIO_Speed={a.speed}")
            if "PinState" in plist:
                L.append(f"{n}.PinState={a.level}")
            L.append(f"{n}.Locked=true")
        else:
            if a.mode:
                L.append(f"{n}.Mode={self.esc(a.mode)}")
        L.append(f"{n}.Signal={self.esc(a.signal)}")

    def _emit_clock(self, L: list[str], ips: list[str]) -> None:
        c = self.clock
        hse_val = c.get("HSE_VALUE", "8000000").strip() or "8000000"
        hse = c.get("HSE", "off")
        L.append(f"RCC.AHBFreq_Value={c['HCLK']}")
        L.append(f"RCC.APB1Freq_Value={c['APB1']}")
        L.append(f"RCC.APB2Freq_Value={c['APB2']}")
        L.append(f"RCC.HCLKFreq_Value={c['HCLK']}")
        L.append(f"RCC.SYSCLKFreq_VALUE={c['SYSCLK']}")
        L.append(f"RCC.HSE_VALUE={hse_val}")
        if hse == "on":
            L.append("RCC.HSEState=RCC_HSE_ON")
        else:
            L.append("RCC.HSEState=RCC_HSE_OFF")
        # 定时器时钟（APB2 上的 TIM1/8/9..，其余 APB1）
        apb2_timers = {"TIM1", "TIM8", "TIM9", "TIM10", "TIM11", "TIM15", "TIM16", "TIM17", "TIM20"}
        for ip in ips:
            if re.match(r"^(TIM|LPTIM)\d+$", ip):
                L.append(f"RCC.{ip}Freq_Value={c['APB2'] if ip in apb2_timers else c['APB1']}")
        L.append("")

    def _emit_ip(self, L: list[str], ip: str) -> None:
        params = self.ip_params.get(ip, {})
        if not params:
            return
        keys = list(params.keys())
        L.append(f"{ip}.IPParameters={','.join(keys)}")
        for k in keys:
            L.append(f"{ip}.{k}={self.esc(params[k])}")
        L.append("")

    # ---------------- 读 .ioc ----------------
    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8", newline="\n") as fp:
            fp.write(self.to_ioc())

    @staticmethod
    def parse_ioc(path: str) -> dict[str, str]:
        d: dict[str, str] = {}
        with open(path, encoding="utf-8", errors="replace") as fp:
            for line in fp:
                line = line.rstrip("\r\n")
                if not line or line.startswith("#"):
                    continue
                if "=" not in line:
                    continue
                k, v = line.split("=", 1)
                d[k.strip()] = v
        return d

    @classmethod
    def from_ioc(cls, data: dict[str, str], mcu: Mcu) -> "Project":
        pr = cls(mcu)
        nb = int(data.get("Mcu.PinsNb", "0") or 0)
        for i in range(nb):
            pname = data.get(f"Mcu.Pin{i}")
            if not pname:
                continue
            a = PinAssign()
            sig = data.get(f"{pname}.Signal", "")
            if not sig:
                continue
            a.signal = sig
            a.mode = data.get(f"{pname}.Mode", "")
            a.label = data.get(f"{pname}.GPIO_Label", "")
            a.pull = data.get(f"{pname}.GPIO_PuPd", "GPIO_NOPULL")
            a.speed = data.get(f"{pname}.GPIO_Speed", "GPIO_SPEED_FREQ_LOW")
            a.level = data.get(f"{pname}.PinState", "GPIO_PIN_RESET")
            a.gpio_mode = (data.get(f"{pname}.GPIO_ModeDefaultEXTI")
                           or data.get(f"{pname}.GPIO_ModeDefaultOutputPP")
                           or data.get(f"{pname}.GPIO_ModeDefaultInput")
                           or data.get(f"{pname}.GPIO_ModeDefaultAnalog") or "")
            a.exti = a.gpio_mode
            pr.pins[pname] = a
        ipnb = int(data.get("Mcu.IPNb", "0") or 0)
        for i in range(ipnb):
            ip = data.get(f"Mcu.IP{i}", "")
            if not ip:
                continue
            plist = [p for p in data.get(f"{ip}.IPParameters", "").split(",") if p]
            params = {p: data.get(f"{ip}.{p}", "") for p in plist}
            if params:
                pr.ip_params[ip] = params
        if data.get("RCC.HSEState") == "RCC_HSE_ON":
            pr.clock["HSE"] = "on"
        pr.clock["HSE_VALUE"] = data.get("RCC.HSE_VALUE", "8000000")
        pr.clock["SYSCLK"] = data.get("RCC.SYSCLKFreq_VALUE", pr.clock["SYSCLK"])
        pr.clock["HCLK"] = data.get("RCC.HCLKFreq_Value", pr.clock["HCLK"])
        pr.clock["APB1"] = data.get("RCC.APB1Freq_Value", pr.clock["APB1"])
        pr.clock["APB2"] = data.get("RCC.APB2Freq_Value", pr.clock["APB2"])
        pr.proj["ProjectName"] = data.get("ProjectManager.ProjectName", pr.proj["ProjectName"])
        pr.proj["ProjectPath"] = data.get("ProjectManager.ProjectPath", pr.proj["ProjectPath"]).replace("\\:", ":")
        pr.proj["Toolchain"] = data.get("ProjectManager.ToolChain", pr.proj["Toolchain"])
        pr.proj["ProjectFileName"] = data.get("ProjectManager.ProjectFileName", pr.proj["ProjectFileName"])
        return pr


def pin_table_rows(pr: Project) -> list[tuple]:
    rows = []
    for name in sorted(pr.pins, key=Project._pin_sort_key):
        a = pr.pins[name]
        p = pr.mcu.find_pin(name)
        rows.append((name, p.position if p else "", p.type if p else "", a.signal, a.mode,
                     a.label, (a.exti if a.signal.startswith("GPIO_EXTI") else a.gpio_mode), a.pull, a.speed, a.level))
    return rows
