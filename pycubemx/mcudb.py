"""STM32CubeMX 芯片数据库解析。

数据来源：STM32CubeMX 安装目录 db/mcu/*.xml（只读，不复制、不改写）。
"""
from __future__ import annotations

import glob
import os
import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field

DEFAULT_DB = r"D:\Stm32CubeMX\db\mcu"


def _tag(el) -> str:
    return el.tag.split("}")[-1]


@dataclass
class Signal:
    name: str
    iomodes: str = ""
    af: str = ""

    @property
    def io_mode_list(self) -> list[str]:
        return [m for m in self.iomodes.split(",") if m]


@dataclass
class Pin:
    name: str
    position: str
    type: str
    signals: list[Signal] = field(default_factory=list)

    @property
    def is_power(self) -> bool:
        return self.type.lower() in ("power", "power_i/o")

    @property
    def gpio_signal(self) -> Signal | None:
        for s in self.signals:
            if s.name == "GPIO":
                return s
        return None

    def port_letter(self) -> str:
        m = re.match(r"P([A-Z])\d+", self.name)
        return m.group(1) if m else ""

    def pin_number(self) -> int | None:
        m = re.match(r"P[A-Z](\d+)", self.name)
        return int(m.group(1)) if m else None


@dataclass
class IP:
    instance: str      # USART1
    name: str          # USART
    version: str       # sci2_v1_1_Cube
    config_file: str   # SPI-STM32F1xx（中间件类才有）

    @property
    def is_gpio_port(self) -> bool:
        return False


@dataclass
class PossibleValue:
    value: str
    comment: str = ""


@dataclass
class RefParam:
    name: str
    comment: str = ""
    type: str = ""
    default: str = ""
    group: str = ""
    visible: bool = True
    condition: str = ""
    minv: str = ""
    maxv: str = ""
    unit: str = ""
    possible: list[PossibleValue] = field(default_factory=list)

    @property
    def is_list(self) -> bool:
        return self.type == "list" or bool(self.possible)


@dataclass
class RefMode:
    name: str
    pins: list[tuple[str, str]] = field(default_factory=list)   # (signal, mode)


@dataclass
class Mcu:
    family: str
    line: str
    package: str
    ref_name: str
    clock_tree: str
    pins: list[Pin]
    ips: list[IP]
    xml_path: str

    @property
    def user_name(self) -> str:
        """STM32F103C(8-B)Tx -> STM32F103C8Tx"""
        return re.sub(r"\(([A-Z0-9]+)(?:-[A-Z0-9]+)?\)", r"\1", self.ref_name)

    def find_pin(self, name: str) -> Pin | None:
        for p in self.pins:
            if p.name == name:
                return p
        # PA0 -> PA0-WKUP ; PC13 -> PC13-TAMPER-RTC
        for p in self.pins:
            if p.name.startswith(name + "-"):
                return p
        return None

    def find_ip(self, instance: str) -> IP | None:
        for ip in self.ips:
            if ip.instance == instance:
                return ip
        return None

    # ------------------------------------------------------------------
    def modes_file(self, ip: IP) -> str | None:
        ipdir = os.path.join(os.path.dirname(self.xml_path), "IP")
        exact = os.path.join(ipdir, f"{ip.name}-{ip.version}_Modes.xml")
        if os.path.exists(exact):
            return exact
        cands = sorted(glob.glob(os.path.join(ipdir, f"{ip.name}-{ip.version}*_Modes.xml")))
        return cands[0] if cands else None

    def ref_params(self, ip: IP) -> list[RefParam]:
        path = self.modes_file(ip)
        if not path:
            return []
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            return []
        out: list[RefParam] = []
        for el in root:
            if _tag(el) != "RefParameter":
                continue
            a = el.attrib
            rp = RefParam(
                name=a.get("Name", ""),
                comment=a.get("Comment", ""),
                type=a.get("Type", ""),
                default=a.get("DefaultValue", ""),
                group=a.get("Group", ""),
                visible=a.get("Visible", "true").lower() != "false",
                condition=a.get("Condition", ""),
                minv=a.get("Min", ""),
                maxv=a.get("Max", ""),
                unit=a.get("Unit", ""),
            )
            cond = el.find("{*}Condition")
            if cond is not None:
                rp.condition = cond.get("Expression", "")
            for ch in el:
                if _tag(ch) == "PossibleValue":
                    rp.possible.append(PossibleValue(ch.get("Value", ""), ch.get("Comment", "")))
            out.append(rp)
        return out

    def ref_modes(self, ip: IP) -> list[RefMode]:
        path = self.modes_file(ip)
        if not path:
            return []
        try:
            root = ET.parse(path).getroot()
        except ET.ParseError:
            return []
        modes: list[RefMode] = []
        for el in root:
            if _tag(el) != "RefMode":
                continue
            rm = RefMode(el.get("Name", ""))
            for sig in el:
                if _tag(sig) == "PinSignal":
                    for pv in sig:
                        if _tag(pv) == "PossibleValue":
                            rm.pins.append((sig.get("Name", ""), pv.get("Value", "")))
            modes.append(rm)
        return modes


# ----------------------------------------------------------------------
class McuDB:
    def __init__(self, path: str = DEFAULT_DB):
        self.path = path
        self.mcus: dict[str, Mcu] = {}       # ref_name -> Mcu
        self._by_user: dict[str, Mcu] = {}
        self.load()

    def load(self) -> None:
        self.mcus.clear()
        self._by_user.clear()
        if not os.path.isdir(self.path):
            return
        for f in glob.glob(os.path.join(self.path, "STM32*.xml")):
            try:
                root = ET.parse(f).getroot()
            except ET.ParseError:
                continue
            if _tag(root) != "Mcu":
                continue
            a = root.attrib
            pins, ips = [], []
            for el in root:
                t = _tag(el)
                if t == "Pin":
                    p = Pin(el.get("Name", ""), el.get("Position", ""), el.get("Type", ""))
                    for s in el:
                        if _tag(s) == "Signal":
                            p.signals.append(Signal(s.get("Name", ""), s.get("IOModes", ""), s.get("AF", "")))
                    pins.append(p)
                elif t == "IP":
                    ips.append(IP(el.get("InstanceName", ""), el.get("Name", ""),
                                  el.get("Version", ""), el.get("ConfigFile", "")))
            # 引脚按 Position 数字排序；非数字（BGA）放后面
            def key(p: Pin):
                return (0, int(p.position)) if p.position.isdigit() else (1, 0)
            pins.sort(key=key)
            m = Mcu(a.get("Family", ""), a.get("Line", ""), a.get("Package", ""),
                    a.get("RefName", os.path.splitext(os.path.basename(f))[0]),
                    a.get("ClockTree", ""), pins, ips, f)
            self.mcus[m.ref_name] = m
            self._by_user.setdefault(m.user_name, m)

    def families(self) -> list[str]:
        return sorted({m.family for m in self.mcus.values()})

    def lines(self, family: str) -> list[str]:
        return sorted({m.line for m in self.mcus.values() if m.family == family})

    def list_mcus(self, family: str | None = None, line: str | None = None) -> list[Mcu]:
        out = [m for m in self.mcus.values()
               if (family is None or m.family == family) and (line is None or m.line == line)]
        return sorted(out, key=lambda m: m.ref_name)

    def get(self, ref_name: str) -> Mcu | None:
        return self.mcus.get(ref_name) or self._by_user.get(ref_name)
