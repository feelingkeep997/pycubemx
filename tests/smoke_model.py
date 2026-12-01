"""非 GUI 的模型层冒烟测试：数据库解析 -> 分配引脚 -> 生成 .ioc -> 读回。"""
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from pycubemx.mcudb import DEFAULT_DB, McuDB
from pycubemx.project import Project, signal_owner

db = McuDB(DEFAULT_DB)
assert db.mcus, "数据库为空"
m = db.get("STM32F103C(8-B)Tx")
assert m, "找不到 F103C8"
print("mcu:", m.user_name, m.package, len(m.pins), "pins", len(m.ips), "ips")
pa9 = m.find_pin("PA9")
assert pa9 and any(s.name == "USART1_TX" for s in pa9.signals), "PA9 没有 USART1_TX"
pc13 = m.find_pin("PC13-TAMPER-RTC")
print("PC13 gpio modes:", pc13.gpio_signal.io_mode_list)

pr = Project(m)
pr.assign(pa9, "USART1_TX")
pr.assign(m.find_pin("PA10"), "USART1_RX")
pr.assign(pc13, "GPIO_Output")
pr.pins["PC13-TAMPER-RTC"].label = "LED"
pr.assign(m.find_pin("PA0"), "GPIO_EXTI")
pr.pins["PA0-WKUP"].label = "KEY"
pr.pins["PA0-WKUP"].pull = "GPIO_PULLUP"
pr.assign(m.find_pin("PB6"), "I2C1_SCL")
pr.assign(m.find_pin("PD0-OSC_IN"), "RCC_OSC_IN")
pr.clock["HSE"] = "on"
pr.proj["ProjectName"] = "demo"
usart = m.find_ip("USART1")
params = m.ref_params(usart)
print("USART1 params:", len(params), "basic:", [p.name for p in params if p.group == "Basic Parameters" and not p.condition][:12])
pr.ip_params["USART1"]["BaudRate"] = "9600"

ioc = pr.to_ioc()
out = os.path.join(tempfile.gettempdir(), "pycubemx_smoke.ioc")
pr.save(out)
print("---- .ioc ----")
print(ioc)
print("---- readback ----")
data = Project.parse_ioc(out)
back = Project.from_ioc(data, m)
assert back.pins["PA9"].signal == "USART1_TX" and back.pins["PA9"].mode == "Asynchronous"
assert back.pins["PC13-TAMPER-RTC"].label == "LED"
assert back.ip_params["USART1"]["BaudRate"] == "9600"
assert back.clock["HSE"] == "on"
print("used_ips:", pr.used_ips())
print("OK ->", out)
