"""PyCubeMX 图形界面（tkinter / ttk）"""
from __future__ import annotations

import json
import math
import os
import re
import subprocess
import sys
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.font import Font

from .mcudb import DEFAULT_DB, Mcu, McuDB, Pin
from .project import (EXTI_OPTIONS, PULL_OPTIONS, SPEED_OPTIONS, SYSTEM_IPS, Project, ip_category,
                      pin_table_rows, signal_owner)

APP_TITLE = "PyCubeMX - STM32 图形化配置工具 (MVP)"
SETTINGS_FILE = os.path.join(os.path.expanduser("~"), ".pycubemx", "settings.json")
DEFAULT_CUBE_EXE = r"D:\Stm32CubeMX\STM32CubeMX.exe"

COLORS = {
    "power": "#f4cccc", "free": "#fff2cc", "gpio": "#b7e1cd", "af": "#c9daf8",
    "rcc": "#f6b26b", "sys": "#ffe599", "body": "#3b3b3b", "selected": "#1a73e8",
}


def load_settings() -> dict:
    try:
        with open(SETTINGS_FILE, encoding="utf-8") as fp:
            return json.load(fp)
    except Exception:
        return {}


def save_settings(d: dict) -> None:
    try:
        os.makedirs(os.path.dirname(SETTINGS_FILE), exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as fp:
            json.dump(d, fp, ensure_ascii=False, indent=2)
    except Exception:
        pass


class App(tk.Tk):
    def __init__(self) -> None:
        super().__init__()
        self.title(APP_TITLE)
        self.geometry("1380x860")
        self.minsize(1100, 700)
        self.settings = load_settings()
        self.db_path = self.settings.get("db", DEFAULT_DB)
        self.cube_exe = self.settings.get("cube_exe", DEFAULT_CUBE_EXE)
        self.db: McuDB | None = None
        self.mcu: Mcu | None = None
        self.project: Project | None = None
        self.ioc_path: str | None = None
        self.pin_items: dict[str, int] = {}
        self.selected_pin: str | None = None
        self.selected_ip: str | None = None
        self.zoom = 1.0
        self._param_widgets: list[tuple[str, object]] = []
        self._style()
        self._build_menu()
        self._build_ui()
        self.load_db()
        self._pick_default_mcu()

    # ------------------------------------------------------------------
    def _style(self) -> None:
        self.option_add("*Font", ("Microsoft YaHei UI", 9))
        st = ttk.Style(self)
        try:
            st.theme_use("clam")
        except tk.TclError:
            pass
        st.configure("Treeview", rowheight=22)
        st.configure("Toolbar.TButton", padding=(8, 3))
        st.configure("Title.TLabel", font=("Microsoft YaHei UI", 10, "bold"))

    def _build_menu(self) -> None:
        mb = tk.Menu(self)
        m_file = tk.Menu(mb, tearoff=0)
        m_file.add_command(label="新建工程", command=self.new_project)
        m_file.add_command(label="打开 .ioc ...", command=self.open_ioc)
        m_file.add_command(label="保存 .ioc ...", command=self.save_ioc)
        m_file.add_separator()
        m_file.add_command(label="在 STM32CubeMX 中打开", command=self.open_in_cubemx)
        m_file.add_command(label="导出引脚表 (Markdown) ...", command=self.export_pin_table)
        m_file.add_separator()
        m_file.add_command(label="退出", command=self.destroy)
        mb.add_cascade(label="文件", menu=m_file)
        m_help = tk.Menu(mb, tearoff=0)
        m_help.add_command(label="关于", command=lambda: messagebox.showinfo(
            "关于", "PyCubeMX MVP\n\n读取本机 STM32CubeMX 数据库，图形化分配引脚、配置外设参数，\n"
                    "导出可被 STM32CubeMX 直接打开的 .ioc 文件。\n\n仅解析 ST 的 XML 数据，不包含 ST 的代码或模板。"))
        mb.add_cascade(label="帮助", menu=m_help)
        self.config(menu=mb)

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        # ---- 工具栏
        tb = ttk.Frame(self, padding=(6, 4))
        tb.pack(fill="x")
        ttk.Label(tb, text="数据库:").pack(side="left")
        self.db_var = tk.StringVar(value=self.db_path)
        ttk.Entry(tb, textvariable=self.db_var, width=28, state="readonly").pack(side="left", padx=(2, 4))
        ttk.Button(tb, text="更改…", style="Toolbar.TButton", command=self.change_db).pack(side="left", padx=(0, 12))
        ttk.Label(tb, text="系列:").pack(side="left")
        self.family_var = tk.StringVar()
        self.family_cb = ttk.Combobox(tb, textvariable=self.family_var, state="readonly", width=10)
        self.family_cb.pack(side="left", padx=(2, 8))
        self.family_cb.bind("<<ComboboxSelected>>", self._on_family)
        ttk.Label(tb, text="子系列:").pack(side="left")
        self.line_var = tk.StringVar()
        self.line_cb = ttk.Combobox(tb, textvariable=self.line_var, state="readonly", width=13)
        self.line_cb.pack(side="left", padx=(2, 8))
        self.line_cb.bind("<<ComboboxSelected>>", self._on_line)
        ttk.Label(tb, text="型号:").pack(side="left")
        self.mcu_var = tk.StringVar()
        self.mcu_cb = ttk.Combobox(tb, textvariable=self.mcu_var, width=24)
        self.mcu_cb.pack(side="left", padx=(2, 12))
        self.mcu_cb.bind("<<ComboboxSelected>>", self._on_mcu)
        self.mcu_cb.bind("<Return>", lambda e: self._on_mcu())
        ttk.Button(tb, text="新建", style="Toolbar.TButton", command=self.new_project).pack(side="left", padx=2)
        ttk.Button(tb, text="打开 .ioc", style="Toolbar.TButton", command=self.open_ioc).pack(side="left", padx=2)
        ttk.Button(tb, text="保存 .ioc", style="Toolbar.TButton", command=self.save_ioc).pack(side="left", padx=2)
        ttk.Button(tb, text="在 CubeMX 中打开", style="Toolbar.TButton", command=self.open_in_cubemx).pack(side="left", padx=2)
        ttk.Button(tb, text="导出引脚表", style="Toolbar.TButton", command=self.export_pin_table).pack(side="left", padx=2)

        # ---- 主体
        main = ttk.PanedWindow(self, orient="horizontal")
        main.pack(fill="both", expand=True, padx=6, pady=(0, 4))

        # 左：外设树
        left = ttk.Frame(main)
        left.columnconfigure(0, weight=1)
        left.rowconfigure(1, weight=1)
        ttk.Label(left, text="外设 / IP", style="Title.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 4))
        self.ip_tree = ttk.Treeview(left, columns=("state",), show="tree headings", selectmode="browse")
        self.ip_tree.heading("#0", text="外设")
        self.ip_tree.heading("state", text="状态")
        self.ip_tree.column("#0", width=150)
        self.ip_tree.column("state", width=90, anchor="center")
        vs = ttk.Scrollbar(left, orient="vertical", command=self.ip_tree.yview)
        self.ip_tree.configure(yscrollcommand=vs.set)
        self.ip_tree.grid(row=1, column=0, sticky="nsew")
        vs.grid(row=1, column=1, sticky="ns")
        self.ip_tree.bind("<<TreeviewSelect>>", self._on_ip_select)
        self.ip_tree.bind("<Double-1>", lambda e: self._on_ip_select())
        main.add(left, weight=0)

        # 中：Pinout 画布 + 引脚表
        center = ttk.Notebook(main)
        self.center_nb = center
        pin_tab = ttk.Frame(center)
        center.add(pin_tab, text="Pinout 引脚图")
        tf = ttk.Frame(pin_tab)
        tf.pack(fill="x", padx=4, pady=2)
        ttk.Label(tf, text="单击选中 · 右键分配信号 · 滚轮缩放").pack(side="left")
        ttk.Button(tf, text="放大 +", command=lambda: self.set_zoom(1.2)).pack(side="right", padx=2)
        ttk.Button(tf, text="缩小 −", command=lambda: self.set_zoom(1 / 1.2)).pack(side="right")
        ttk.Button(tf, text="适应窗口", command=lambda: self.set_zoom(None)).pack(side="right")
        cf = ttk.Frame(pin_tab)
        cf.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(cf, background="#fafafa", highlightthickness=0)
        cvx = ttk.Scrollbar(cf, orient="horizontal", command=self.canvas.xview)
        cvy = ttk.Scrollbar(cf, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=cvx.set, yscrollcommand=cvy.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        cvx.grid(row=1, column=0, sticky="ew")
        cvy.grid(row=0, column=1, sticky="ns")
        cf.rowconfigure(0, weight=1)
        cf.columnconfigure(0, weight=1)
        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<Button-3>", self._on_canvas_right)
        self.canvas.bind("<Motion>", self._on_canvas_motion)
        self.canvas.bind("<MouseWheel>", self._on_wheel)
        self.canvas.bind("<Configure>", lambda e: self._fit_if_needed())

        table_tab = ttk.Frame(center)
        center.add(table_tab, text="引脚表")
        cols = ("pos", "type", "signal", "mode", "label", "gpio", "pull", "speed", "level")
        self.pin_table = ttk.Treeview(table_tab, columns=cols, show="headings")
        heads = {"pos": "序号", "type": "类型", "signal": "信号", "mode": "Mode", "label": "标签",
                 "gpio": "GPIO 模式", "pull": "上下拉", "speed": "速度", "level": "电平"}
        self.pin_table.heading("#0", text="引脚")
        for c in cols:
            self.pin_table.heading(c, text=heads[c])
            self.pin_table.column(c, width=95 if c in ("gpio", "pull", "speed", "level") else 70)
        self.pin_table.column("#0", width=110)
        tvs = ttk.Scrollbar(table_tab, orient="vertical", command=self.pin_table.yview)
        self.pin_table.configure(yscrollcommand=tvs.set)
        self.pin_table.pack(side="left", fill="both", expand=True)
        tvs.pack(side="right", fill="y")
        self.pin_table.bind("<<TreeviewSelect>>", self._on_table_select)
        main.add(center, weight=1)

        # 右：属性面板
        right = ttk.Notebook(main)
        self.right_nb = right
        self._build_pin_panel(right)
        self._build_ip_panel(right)
        self._build_clock_panel(right)
        self._build_project_panel(right)
        main.add(right, weight=0)

        # 状态栏
        self.status = tk.StringVar(value="就绪")
        ttk.Label(self, textvariable=self.status, anchor="w", relief="sunken", padding=(6, 2)).pack(fill="x")

    # ------------------------------------------------------------------
    def _build_pin_panel(self, nb) -> None:
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="引脚属性")
        self.pin_info = tk.StringVar(value="未选中引脚")
        ttk.Label(f, textvariable=self.pin_info, style="Title.TLabel", wraplength=320).pack(anchor="w", pady=(0, 6))
        ttk.Label(f, text="分配信号:").pack(anchor="w")
        self.sig_var = tk.StringVar()
        self.sig_cb = ttk.Combobox(f, textvariable=self.sig_var, width=44)
        self.sig_cb.pack(fill="x", pady=(0, 4))
        bf = ttk.Frame(f)
        bf.pack(fill="x")
        ttk.Button(bf, text="应用", command=self._apply_signal).pack(side="left")
        ttk.Button(bf, text="清除分配", command=self._clear_signal).pack(side="left", padx=4)
        ttk.Separator(f).pack(fill="x", pady=8)
        self.gpio_frame = ttk.LabelFrame(f, text="GPIO 参数", padding=6)
        self.gpio_frame.pack(fill="x")
        rows = [("标签 (GPIO_Label):", "label", None), ("上下拉:", "pull", PULL_OPTIONS),
                ("速度:", "speed", SPEED_OPTIONS), ("输出电平:", "level", ["GPIO_PIN_RESET", "GPIO_PIN_SET"]),
                ("EXTI 触发:", "exti", [v for _, v in EXTI_OPTIONS])]
        self.pin_vars: dict[str, tk.StringVar] = {}
        self.pin_widgets: dict[str, object] = {}
        for i, (lbl, key, opts) in enumerate(rows):
            ttk.Label(self.gpio_frame, text=lbl).grid(row=i, column=0, sticky="w", pady=2)
            v = tk.StringVar()
            self.pin_vars[key] = v
            w: object
            if opts:
                w = ttk.Combobox(self.gpio_frame, textvariable=v, values=opts, width=30)
            else:
                w = ttk.Entry(self.gpio_frame, textvariable=v, width=32)
            w.grid(row=i, column=1, sticky="w", pady=2, padx=(6, 0))
            self.pin_widgets[key] = w
            v.trace_add("write", lambda *_e, k=key: self._on_pin_param(k))
        self.exti_label = None

    def _build_ip_panel(self, nb) -> None:
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="外设参数")
        self.ip_info = tk.StringVar(value="在左侧选择外设")
        ttk.Label(f, textvariable=self.ip_info, style="Title.TLabel", wraplength=320).pack(anchor="w", pady=(0, 6))
        self.ip_hint = tk.StringVar()
        ttk.Label(f, textvariable=self.ip_hint, wraplength=320, foreground="#666").pack(anchor="w", pady=(0, 6))
        self.param_host = ttk.Frame(f)
        self.param_host.pack(fill="both", expand=True)

    def _build_clock_panel(self, nb) -> None:
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="时钟")
        self.clk_vars: dict[str, tk.StringVar] = {}
        ttk.Label(f, text="基础时钟（写 .ioc 后 CubeMX 会重新求解整棵时钟树）", wraplength=320, foreground="#666").pack(anchor="w", pady=(0, 8))
        self.hse_on = tk.BooleanVar(value=False)
        ttk.Checkbutton(f, text="启用 HSE 外部晶振", variable=self.hse_on, command=self._on_clock).pack(anchor="w")
        for key, lbl in [("HSE_VALUE", "HSE 频率 (MHz)"), ("SYSCLK", "SYSCLK (MHz)"), ("HCLK", "HCLK (MHz)"),
                         ("APB1", "APB1 (MHz)"), ("APB2", "APB2 (MHz)")]:
            v = tk.StringVar()
            self.clk_vars[key] = v
            ttk.Label(f, text=lbl).pack(anchor="w", pady=(6, 0))
            ttk.Entry(f, textvariable=v, width=12).pack(anchor="w")
            v.trace_add("write", lambda *_e, k=key: self._on_clock(k))
        self.clk_warn = tk.StringVar()
        ttk.Label(f, textvariable=self.clk_warn, foreground="#b00020", wraplength=320).pack(anchor="w", pady=(10, 0))

    def _build_project_panel(self, nb) -> None:
        f = ttk.Frame(nb, padding=8)
        nb.add(f, text="工程")
        self.proj_vars: dict[str, tk.StringVar] = {}
        for key, lbl in [("ProjectName", "工程名"), ("ProjectPath", "生成路径"), ("ProjectFileName", ".ioc 文件名")]:
            ttk.Label(f, text=lbl).pack(anchor="w", pady=(6, 0))
            v = tk.StringVar()
            self.proj_vars[key] = v
            ttk.Entry(f, textvariable=v, width=40).pack(anchor="w")
        ttk.Label(f, text="工具链").pack(anchor="w", pady=(6, 0))
        v = tk.StringVar(value="Makefile")
        self.proj_vars["Toolchain"] = v
        ttk.Combobox(f, textvariable=v, values=["Makefile", "STM32CubeIDE", "MDK-ARM", "EWARM", "TrueSTUDIO"],
                     state="readonly", width=40).pack(anchor="w")
        for pv in self.proj_vars.values():
            pv.trace_add("write", self._on_proj_var)
        ttk.Label(f, text="※ 以上为 .ioc 里的工程字段，生成代码仍由 CubeMX 完成。", wraplength=320, foreground="#666").pack(anchor="w", pady=(10, 0))

    # ------------------------------------------------------------------
    # 数据库 / 型号选择
    # ------------------------------------------------------------------
    def load_db(self) -> None:
        self.status.set(f"加载数据库 {self.db_path} ...")
        self.update_idletasks()
        self.db = McuDB(self.db_path)
        fams = self.db.families()
        self.family_cb["values"] = fams
        if not fams:
            self.status.set("数据库为空，请更改路径")
            return
        pref = self.settings.get("family") or ("STM32F1" if "STM32F1" in fams else fams[0])
        self.family_var.set(pref if pref in fams else fams[0])
        self._fill_lines()
        self.status.set(f"就绪 · 数据库 {len(self.db.mcus)} 颗芯片")

    def change_db(self) -> None:
        p = filedialog.askdirectory(title="选择 STM32CubeMX 的 db/mcu 目录", initialdir=self.db_path)
        if not p:
            return
        self.db_path = p
        self.db_var.set(p)
        self.settings["db"] = p
        save_settings(self.settings)
        self.load_db()

    def _fill_lines(self) -> None:
        lines = self.db.lines(self.family_var.get())
        self.line_cb["values"] = lines
        pref = self.settings.get("line") or ("STM32F103" if "STM32F103" in lines else (lines[0] if lines else ""))
        self.line_var.set(pref if pref in lines else (lines[0] if lines else ""))
        self._fill_mcus()

    def _fill_mcus(self) -> None:
        mcus = self.db.list_mcus(self.family_var.get(), self.line_var.get())
        self.mcu_cb["values"] = [m.ref_name for m in mcus]
        self._mcu_list = mcus

    def _on_family(self, _e=None) -> None:
        self.settings["family"] = self.family_var.get()
        save_settings(self.settings)
        self._fill_lines()

    def _on_line(self, _e=None) -> None:
        self.settings["line"] = self.line_var.get()
        save_settings(self.settings)
        self._fill_mcus()

    def _on_mcu(self, _e=None) -> None:
        ref = self.mcu_var.get().strip()
        m = self.db.get(ref) if self.db else None
        if not m:
            cands = [x for x in getattr(self, "_mcu_list", []) if x.ref_name.startswith(ref)]
            m = cands[0] if cands else None
        if m:
            self.set_mcu(m)

    def _pick_default_mcu(self) -> None:
        if not self.db:
            return
        want = self.settings.get("mcu", "STM32F103C(8-B)Tx")
        m = self.db.get(want) or (self.db.list_mcus()[0] if self.db.list_mcus() else None)
        if m:
            self.family_var.set(m.family)
            self._fill_lines()
            self.line_var.set(m.line)
            self._fill_mcus()
            self.set_mcu(m)

    def set_mcu(self, m: Mcu) -> None:
        if not m:
            return
        self.mcu = m
        # 同步工具栏三级下拉，避免出现"型号是 F103 但系列显示 G0"的错位
        if self.family_var.get() != m.family:
            self.family_var.set(m.family)
            lines = self.db.lines(m.family)
            self.line_cb["values"] = lines
        if self.line_var.get() != m.line:
            self.line_var.set(m.line)
            self._fill_mcus()
        self.mcu_var.set(m.ref_name)
        self.settings.update({"mcu": m.ref_name, "family": m.family, "line": m.line})
        save_settings(self.settings)
        self.project = Project(m)
        self.ioc_path = None
        self._sync_project_vars()
        self.refresh_all()
        self.status.set(f"{m.user_name} · {m.package} · {len(m.pins)} 引脚 · {len(m.ips)} 个 IP")

    def new_project(self) -> None:
        if self.mcu:
            self.set_mcu(self.mcu)
            self.status.set("已新建工程")

    # ------------------------------------------------------------------
    # 刷新
    # ------------------------------------------------------------------
    def _sync_project_vars(self) -> None:
        pr = self.project
        if not pr:
            return
        self._sync_clock_from_proj()
        for k, v in self.proj_vars.items():
            v.set(pr.proj.get(k, ""))
        self._refresh_ip_tree()

    def refresh_all(self) -> None:
        self._refresh_ip_tree()
        self.draw_pinout()
        self.refresh_pin_table()
        self._show_pin_panel()
        self._show_ip_panel()

    def _refresh_ip_tree(self) -> None:
        t = self.ip_tree
        t.delete(*t.get_children())
        if not (self.mcu and self.project):
            return
        used = set(self.project.used_ips()) | {signal_owner(a.signal) for a in self.project.pins.values() if not a.is_gpio}
        cats: dict[str, list] = {}
        for ip in self.mcu.ips:
            if ip.instance in SYSTEM_IPS:
                continue
            cats.setdefault(ip_category(ip.name), []).append(ip)
        for cat in sorted(cats):
            node = t.insert("", "end", text=cat, open=True, values=("",))
            for ip in sorted(cats[cat], key=lambda x: x.instance):
                on = ip.instance in used or ip.instance in self.project.ip_params
                state = "已启用" if on else ""
                t.insert(node, "end", iid=ip.instance, text=ip.instance, values=(state,),
                         tags=("on",) if on else ())
        t.tag_configure("on", foreground="#0b8043", font=("Microsoft YaHei UI", 9, "bold"))
        node = t.insert("", "end", text="引脚 (GPIO)", open=False, values=("",))
        gpins = sorted(n for n, a in self.project.pins.items() if a.is_gpio)
        for n in gpins:
            t.insert(node, "end", iid=f"PIN::{n}", text=n, values=(self.project.pins[n].signal,))

    def refresh_pin_table(self) -> None:
        t = self.pin_table
        t.delete(*t.get_children())
        if not self.project:
            return
        for name, pos, typ, sig, mode, label, gpio, pull, speed, level in pin_table_rows(self.project):
            t.insert("", "end", iid=name, text=name, values=(pos, typ, sig, mode, label, gpio, pull, speed, level))

    # ------------------------------------------------------------------
    # Pinout 绘制
    # ------------------------------------------------------------------
    def pin_color(self, p: Pin) -> str:
        a = self.project.pins.get(p.name) if self.project else None
        if p.is_power:
            return COLORS["power"]
        if not a:
            return COLORS["free"]
        if a.is_gpio:
            return COLORS["gpio"]
        owner = signal_owner(a.signal)
        if owner == "RCC":
            return COLORS["rcc"]
        if owner == "SYS":
            return COLORS["sys"]
        return COLORS["af"]

    def draw_pinout(self) -> None:
        c = self.canvas
        c.delete("all")
        self.pin_items.clear()
        self._fit_done = False
        if not self.mcu:
            return
        m = self.mcu
        digit = [p for p in m.pins if p.position.isdigit()]
        grid = [p for p in m.pins if not p.position.isdigit()]
        pkg = m.package.upper()
        if digit and re.search(r"DIP|SOIC|SO-?8|TSSOP|SSOP|MSOP|SOP|UFQFPN|DFN", pkg) and not re.search(r"QFP|QFN|BGA|LQFP|TQFP|PQFP", pkg):
            sides = 2
        else:
            sides = 4
        per = math.ceil(len(digit) / sides) if digit else 0
        pitch, lab = 24, 170
        bw = max(per * pitch, 220) if sides == 4 else 320
        bh = per * pitch if sides == 4 else max(len(digit) * pitch, 120)
        ox, oy = lab + 30, lab + 30
        W, H = ox * 2 + bw, oy * 2 + bh
        self._geom = dict(ox=ox, oy=oy, bw=bw, bh=bh, pitch=pitch, lab=lab, W=W, H=H)

        def cell(x, y, w, h, p: Pin, anchor, angle):
            fill = self.pin_color(p)
            r = c.create_rectangle(x, y, x + w, y + h, fill=fill, outline="#bbbbbb", tags=("pin", p.name))
            self.pin_items[p.name] = r
            a = self.project.pins.get(p.name) if self.project else None
            sig = a.signal if a else ""
            col = "#7f1d1d" if p.is_power else "#111"
            if angle == 0:
                # 左侧：信号靠外(左)、引脚名靠芯片(右)；右侧反之
                if anchor == "w":
                    c.create_text(x + w - 6, y + h / 2, text=p.name, fill=col, font=("Consolas", 8), anchor="e", tags=("pin", p.name))
                else:
                    c.create_text(x + 6, y + h / 2, text=p.name, fill=col, font=("Consolas", 8), anchor="w", tags=("pin", p.name))
            else:
                c.create_text(x + w / 2, y + h / 2, text=p.name, fill=col, font=("Consolas", 8), angle=angle, tags=("pin", p.name))
            if sig:
                c.itemconfigure(r, outline="#2e7d32", width=2)
            # 信号名放在远离芯片一侧
            if sig:
                if anchor == "w":
                    c.create_text(x + 4, y + h / 2, text=sig, fill="#0d47a1", font=("Consolas", 8, "bold"), anchor="w", tags=("pin", p.name))
                elif anchor == "e":
                    c.create_text(x + w - 4, y + h / 2, text=sig, fill="#0d47a1", font=("Consolas", 8, "bold"), anchor="e", tags=("pin", p.name))
                elif anchor == "n":
                    c.create_text(x + w / 2, y + 4, text=sig, fill="#0d47a1", font=("Consolas", 8, "bold"), angle=angle, tags=("pin", p.name))
                else:
                    c.create_text(x + w / 2, y + h - 4, text=sig, fill="#0d47a1", font=("Consolas", 8, "bold"), angle=angle, tags=("pin", p.name))

        for i, p in enumerate(digit):
            side, idx = divmod(i, per)
            if sides == 2:
                side = 0 if i < per else 1
                idx = i % per
                if side == 0:   # 左：上→下
                    cell(ox - lab, oy + idx * pitch, lab, pitch, p, "w", 0)
                    c.create_text(ox + 10, oy + idx * pitch + pitch / 2, text=p.position, fill="#fff", font=("Consolas", 7), tags=("pin", p.name))
                else:           # 右：下→上
                    yy = oy + (len(digit) - per - 1 - idx) * pitch if len(digit) - per > idx else oy + idx * pitch
                    cell(ox + bw, yy, lab, pitch, p, "e", 0)
                    c.create_text(ox + bw - 10, yy + pitch / 2, text=p.position, fill="#fff", font=("Consolas", 7), tags=("pin", p.name))
                continue
            if side == 0:       # 左：上→下
                cell(ox - lab, oy + idx * pitch, lab, pitch, p, "w", 0)
                c.create_text(ox + 10, oy + idx * pitch + pitch / 2, text=p.position, fill="#fff", font=("Consolas", 7), tags=("pin", p.name))
            elif side == 1:     # 下：左→右
                cell(ox + idx * pitch, oy + bh, pitch, lab, p, "s", 90)
                c.create_text(ox + idx * pitch + pitch / 2, oy + bh - 10, text=p.position, fill="#fff", font=("Consolas", 7), tags=("pin", p.name))
            elif side == 2:     # 右：下→上
                cell(ox + bw, oy + (per - 1 - idx) * pitch, lab, pitch, p, "e", 0)
                c.create_text(ox + bw - 10, oy + (per - 1 - idx) * pitch + pitch / 2, text=p.position, fill="#fff", font=("Consolas", 7), tags=("pin", p.name))
            else:               # 上：右→左
                cell(ox + (per - 1 - idx) * pitch, oy - lab, pitch, lab, p, "n", 90)
                c.create_text(ox + (per - 1 - idx) * pitch + pitch / 2, oy + 10, text=p.position, fill="#fff", font=("Consolas", 7), tags=("pin", p.name))

        c.create_rectangle(ox, oy, ox + bw, oy + bh, fill=COLORS["body"], outline="#111", width=2)
        c.create_text(ox + bw / 2, oy + bh / 2 - 10, text=m.user_name, fill="white", font=("Consolas", 13, "bold"))
        c.create_text(ox + bw / 2, oy + bh / 2 + 14, text=m.package, fill="#cccccc", font=("Consolas", 10))
        c.create_arc(ox + 10, oy + 10, ox + 30, oy + 30, start=0, extent=90, fill="#888", outline="#888")  # 1 脚标记

        # 图例
        lx, ly = 10, H + 14
        for key, txt in [("free", "未分配"), ("gpio", "GPIO"), ("af", "外设复用"), ("rcc", "时钟"), ("sys", "系统/调试"), ("power", "电源")]:
            c.create_rectangle(lx, ly, lx + 14, ly + 14, fill=COLORS[key], outline="#999")
            c.create_text(lx + 20, ly + 7, text=txt, anchor="w", font=("Microsoft YaHei UI", 8))
            lx += 110
        if grid:
            gy = H + 40
            c.create_text(10, gy, text="非数字编号引脚 (BGA/WLCSP)：", anchor="w", font=("Microsoft YaHei UI", 8, "bold"))
            gx = 10
            for p in grid:
                r = c.create_rectangle(gx, gy + 18, gx + 54, gy + 36, fill=self.pin_color(p), outline="#999", tags=("pin", p.name))
                c.create_text(gx + 27, gy + 27, text=p.position, font=("Consolas", 7), tags=("pin", p.name))
                self.pin_items[p.name] = r
                gx += 58
                if gx > W - 60:
                    gx = 10
                    gy += 40
            H = gy + 60
        c.configure(scrollregion=(0, 0, W, H))
        self._base_H = H
        self.set_zoom(None)

    def set_zoom(self, factor) -> None:
        c = self.canvas
        if not hasattr(self, "_geom"):
            return
        if factor is None:
            cw = c.winfo_width() or 900
            ch = c.winfo_height() or 700
            g = self._geom
            f = min(1.6, max(0.3, min(cw / (g["W"] + 10), ch / (g["H"] + 10))))
            if f == self.zoom:
                return
            factor = f / self.zoom
        c.scale("all", 0, 0, factor, factor)
        self.zoom *= factor
        bb = c.bbox("all")
        if bb:
            c.configure(scrollregion=bb)

    def _fit_if_needed(self) -> None:
        if not getattr(self, "_fit_done", True) and self.mcu:
            self._fit_done = True
            self.set_zoom(None)

    def _on_wheel(self, e) -> None:
        if e.state & 0x4:  # Ctrl
            self.set_zoom(1.1 if e.delta > 0 else 1 / 1.1)
        else:
            self.canvas.yview_scroll(-1 if e.delta > 0 else 1, "units")

    def _pin_at(self, x, y) -> str | None:
        ids = self.canvas.find_overlapping(x, y, x, y)
        for i in ids:
            tags = self.canvas.gettags(i)
            if "pin" in tags:
                return tags[tags.index("pin") + 1]
        return None

    def _on_canvas_click(self, e) -> None:
        name = self._pin_at(self.canvas.canvasx(e.x), self.canvas.canvasy(e.y))
        if name:
            self.select_pin(name)

    def _on_canvas_right(self, e) -> None:
        name = self._pin_at(self.canvas.canvasx(e.x), self.canvas.canvasy(e.y))
        if not name or not self.mcu:
            return
        self.select_pin(name)
        p = self.mcu.find_pin(name)
        if not p or p.is_power:
            return
        menu = tk.Menu(self, tearoff=0)
        g = p.gpio_signal
        if g:
            modes = g.io_mode_list
            if "Input" in modes:
                menu.add_command(label="GPIO_Input", command=lambda: self._quick(p.name, "GPIO_Input"))
            if "Output" in modes:
                menu.add_command(label="GPIO_Output", command=lambda: self._quick(p.name, "GPIO_Output"))
            if "Analog" in modes:
                menu.add_command(label="GPIO_Analog", command=lambda: self._quick(p.name, "GPIO_Analog"))
            if "EXTI" in modes:
                menu.add_command(label="GPIO_EXTI", command=lambda: self._quick(p.name, "GPIO_EXTI"))
            if "EVENTOUT" in modes:
                menu.add_command(label="GPIO_EventOut", command=lambda: self._quick(p.name, "GPIO_EventOut"))
            menu.add_separator()
        for s in p.signals:
            if s.name == "GPIO":
                continue
            lbl = s.name + (f"  (AF{s.af})" if s.af else "")
            menu.add_command(label=lbl, command=lambda v=s.name: self._quick(p.name, v))
        cur = self.project.pins.get(name)
        if cur:
            menu.add_separator()
            menu.add_command(label=f"清除: {cur.signal}", command=lambda: self._quick(p.name, ""))
        menu.tk_popup(e.x_root, e.y_root)

    def _on_canvas_motion(self, e) -> None:
        name = self._pin_at(self.canvas.canvasx(e.x), self.canvas.canvasy(e.y))
        if name and self.mcu:
            p = self.mcu.find_pin(name)
            a = self.project.pins.get(name) if self.project else None
            self.status.set(f"{name}  #{p.position}  {p.type}  →  {a.signal if a else '未分配'}  "
                            f"[{', '.join(s.name for s in p.signals if s.name != 'GPIO') or '仅 GPIO'}]")
        else:
            self.canvas.configure(cursor="")

    def _quick(self, pin_name: str, signal: str) -> None:
        p = self.mcu.find_pin(pin_name)
        if not p or p.is_power:
            self.status.set(f"{pin_name}: 电源脚或不存在，不能分配")
            return
        if signal:
            self.project.assign(p, signal)
        else:
            self.project.unassign(pin_name)
        self.refresh_all()
        self.select_pin(pin_name)

    # ------------------------------------------------------------------
    # 选择 / 右侧面板
    # ------------------------------------------------------------------
    def _on_table_select(self, _e=None) -> None:
        sel = self.pin_table.selection()
        if sel:
            self.select_pin(sel[0])

    def select_pin(self, name: str) -> None:
        self.selected_pin = name
        for n, rid in self.pin_items.items():
            self.canvas.itemconfigure(rid, outline=COLORS["selected"] if n == name else "#bbbbbb",
                                      width=3 if n == name else 1)
        self.right_nb.select(0)
        self._show_pin_panel()

    def _show_pin_panel(self) -> None:
        name = self.selected_pin
        p = self.mcu.find_pin(name) if (name and self.mcu) else None
        if not p:
            self.pin_info.set("未选中引脚")
            self.sig_cb["values"] = []
            self.gpio_frame.pack_forget()
            return
        a = self.project.pins.get(name)
        self.pin_info.set(f"{name}   #{p.position}   {p.type}")
        opts = []
        g = p.gpio_signal
        if g:
            mm = g.io_mode_list
            opts += [o for o, need in [("GPIO_Input", "Input"), ("GPIO_Output", "Output"), ("GPIO_Analog", "Analog"),
                                       ("GPIO_EXTI", "EXTI"), ("GPIO_EventOut", "EVENTOUT")] if need in mm]
        opts += [s.name for s in p.signals if s.name != "GPIO"]
        self.sig_cb["values"] = opts
        self.sig_var.set(a.signal if a else "")
        is_gpio = bool(a and a.is_gpio)
        if is_gpio:
            self.gpio_frame.pack(fill="x", pady=(6, 0))
            self.pin_widgets["label"].configure(state="normal")
            for k in ("pull", "speed", "level", "exti"):
                self.pin_widgets[k].configure(state="readonly")
            self.pin_vars["label"].set(a.label)
            self.pin_vars["pull"].set(a.pull)
            self.pin_vars["speed"].set(a.speed)
            self.pin_vars["level"].set(a.level)
            self.pin_vars["exti"].set(a.exti)
        else:
            self.gpio_frame.pack_forget()

    def _on_pin_param(self, key: str) -> None:
        if not (self.project and self.selected_pin):
            return
        a = self.project.pins.get(self.selected_pin)
        if not a or not a.is_gpio:
            return
        val = self.pin_vars[key].get()
        if key == "label":
            a.label = val
        elif key == "pull":
            a.pull = val or "GPIO_NOPULL"
        elif key == "speed":
            a.speed = val or "GPIO_SPEED_FREQ_LOW"
        elif key == "level":
            a.level = val or "GPIO_PIN_RESET"
        elif key == "exti":
            a.exti = val
            a.gpio_mode = val
        self._refresh_ip_tree()
        self.refresh_pin_table()

    def _apply_signal(self) -> None:
        if not (self.project and self.selected_pin):
            return
        sig = self.sig_var.get().strip()
        p = self.mcu.find_pin(self.selected_pin)
        if not sig:
            self.project.unassign(p.name)
        else:
            self.project.assign(p, sig)
        self.refresh_all()
        self.select_pin(p.name)

    def _clear_signal(self) -> None:
        if self.project and self.selected_pin:
            self.project.unassign(self.selected_pin)
            self.refresh_all()
            self.select_pin(self.selected_pin)

    # ------------------------------------------------------------------
    def _on_ip_select(self, _e=None) -> None:
        sel = self.ip_tree.selection()
        if not sel:
            return
        iid = sel[0]
        if iid.startswith("PIN::"):
            self.select_pin(iid[5:])
            return
        self.selected_ip = iid
        self.right_nb.select(1)
        self._show_ip_panel()

    def _show_ip_panel(self) -> None:
        for w in self.param_host.winfo_children():
            w.destroy()
        self._param_widgets.clear()
        ip = self.mcu.find_ip(self.selected_ip) if (self.mcu and self.selected_ip) else None
        if not ip:
            self.ip_info.set("在左侧选择外设")
            self.ip_hint.set("")
            return
        self.ip_info.set(f"{ip.instance}  ({ip.name} {ip.version})")
        params = self.mcu.ref_params(ip)
        cur = self.project.ip_params.get(ip.instance, {})
        basic = [p for p in params if p.visible and p.group == "Basic Parameters" and not p.condition]
        if not basic:
            basic = [p for p in params if p.visible and not p.condition]
        self.ip_hint.set("参数定义来自 " + (os.path.basename(self.mcu.modes_file(ip) or "?")) + f" · 显示 {len(basic)}/{len(params)} 项")
        if not basic:
            return
        for i, rp in enumerate(basic):
            lbl = rp.comment or rp.name
            ttk.Label(self.param_host, text=lbl + (f" [{rp.unit}]" if rp.unit else "")).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 6))
            v = tk.StringVar(value=cur.get(rp.name, rp.default))
            if rp.is_list:
                values = [pv.value for pv in rp.possible]
                w = ttk.Combobox(self.param_host, textvariable=v, values=values, width=30)
                if values and v.get() not in values:
                    v.set(values[0])
                w.configure(state="readonly")
            else:
                w = ttk.Entry(self.param_host, textvariable=v, width=32)
            w.grid(row=i, column=1, sticky="w", pady=3)
            self._param_widgets.append((rp.name, v))
            v.trace_add("write", lambda *_e, n=rp.name, var=v, d=rp.default: self._on_param(ip.instance, n, var, d))
            if rp.possible:
                ttk.Label(self.param_host, text=next((pv.comment for pv in rp.possible if pv.value == v.get()), ""),
                          foreground="#777", wraplength=200).grid(row=i, column=2, sticky="w", padx=4)
        ttk.Label(self.param_host, text="※ 灰色条件参数未显示；完整参数请在 CubeMX 中调整。", foreground="#999").grid(
            row=len(basic), column=0, columnspan=3, sticky="w", pady=(10, 0))

    def _on_param(self, ip: str, name: str, var, default: str) -> None:
        val = var.get()
        cur = self.project.ip_params.setdefault(ip, {})
        if val and val != default:
            cur[name] = val
        else:
            cur.pop(name, None)
            if not cur and ip not in {signal_owner(a.signal) for a in self.project.pins.values() if not a.is_gpio}:
                self.project.ip_params.pop(ip, None)
        self._refresh_ip_tree()

    # ------------------------------------------------------------------
    def _on_clock(self, key=None) -> None:
        if not self.project:
            return
        c = self.project.clock
        c["HSE"] = "on" if self.hse_on.get() else "off"
        warn = ""
        for k, v in self.clk_vars.items():
            s = v.get().strip()
            if not s:
                continue
            try:
                if k == "HSE_VALUE" and s.replace(".", "", 1).isdigit():
                    c[k] = str(int(float(s) * 1_000_000))
                elif s.isdigit():
                    c[k] = str(int(s) * 1_000_000) if int(s) < 1000 else s
                else:
                    warn = f"{k} 请填数字"
            except ValueError:
                warn = f"{k} 请填数字"
        try:
            if int(c["APB1"]) > int(c["HCLK"]) or int(c["APB2"]) > int(c["HCLK"]):
                warn = "APB 频率不能高于 HCLK"
            if self.mcu and self.mcu.family == "STM32F1" and int(c["APB1"]) > 36_000_000:
                warn = "F1 的 APB1 上限 36 MHz"
        except ValueError:
            pass
        self.clk_warn.set(warn)

    def _sync_clock_from_proj(self) -> None:
        pr = self.project
        for k, v in self.clk_vars.items():
            raw = pr.clock.get(k, "")
            v.set(str(int(raw) // 1_000_000) if raw.isdigit() else raw)
        self.hse_on.set(pr.clock.get("HSE") == "on")

    def _on_proj_var(self, *_e) -> None:
        if self.project:
            for k, v in self.proj_vars.items():
                self.project.proj[k] = v.get()

    # ------------------------------------------------------------------
    # 文件操作
    # ------------------------------------------------------------------
    def open_ioc(self) -> None:
        p = filedialog.askopenfilename(title="打开 .ioc", filetypes=[("STM32CubeMX 工程", "*.ioc")],
                                       initialdir=self.settings.get("last_dir") or os.path.expanduser("~"))
        if not p:
            return
        data = Project.parse_ioc(p)
        ref = data.get("Mcu.UserName") or data.get("Mcu.Name") or ""
        m = self.db.get(ref) if self.db else None
        if not m:
            messagebox.showerror("找不到芯片", f"数据库里没有 {ref}\n请先选择正确的 db/mcu 目录。")
            return
        self.family_var.set(m.family)
        self._fill_lines()
        self.line_var.set(m.line)
        self._fill_mcus()
        self.mcu = m
        self.mcu_var.set(m.ref_name)
        self.project = Project.from_ioc(data, m)
        self.ioc_path = p
        self.settings["last_dir"] = os.path.dirname(p)
        save_settings(self.settings)
        self._sync_clock_from_proj()
        for k, v in self.proj_vars.items():
            v.set(self.project.proj.get(k, ""))
        self.refresh_all()
        self.status.set(f"已打开 {p} · {len(self.project.pins)} 个引脚分配")

    def save_ioc(self) -> None:
        if not self.project:
            return
        self._on_proj_var()
        if self.ioc_path:
            p = self.ioc_path
        else:
            p = filedialog.asksaveasfilename(title="保存 .ioc", defaultextension=".ioc",
                                             initialfile=self.project.proj.get("ProjectFileName") or "project.ioc",
                                             initialdir=self.settings.get("last_dir") or os.path.expanduser("~"),
                                             filetypes=[("STM32CubeMX 工程", "*.ioc")])
        if not p:
            return
        self.project.save(p)
        self.ioc_path = p
        self.project.proj["ProjectFileName"] = os.path.basename(p)
        self.settings["last_dir"] = os.path.dirname(p)
        save_settings(self.settings)
        self.status.set(f"已保存 {p}")

    def open_in_cubemx(self) -> None:
        if not self.ioc_path or not os.path.exists(self.ioc_path):
            self.save_ioc()
        if not self.ioc_path:
            return
        exe = self.cube_exe
        if not os.path.exists(exe):
            p = filedialog.askopenfilename(title="选择 STM32CubeMX.exe", filetypes=[("STM32CubeMX", "*.exe")])
            if not p:
                return
            exe = p
            self.cube_exe = p
            self.settings["cube_exe"] = p
            save_settings(self.settings)
        try:
            subprocess.Popen([exe, self.ioc_path])
            self.status.set("已交给 STM32CubeMX 打开")
        except Exception as ex:
            messagebox.showerror("启动失败", str(ex))

    def export_pin_table(self) -> None:
        if not self.project:
            return
        p = filedialog.asksaveasfilename(title="导出引脚表", defaultextension=".md",
                                         initialfile=(self.project.proj.get("ProjectName") or "pins") + "_pins.md",
                                         filetypes=[("Markdown", "*.md")])
        if not p:
            return
        rows = pin_table_rows(self.project)
        L = [f"# {self.mcu.user_name} 引脚分配表", "",
             "| 引脚 | 序号 | 类型 | 信号 | Mode | 标签 | GPIO 模式 | 上下拉 | 速度 | 电平 |",
             "|---|---|---|---|---|---|---|---|---|---|"]
        for r in rows:
            L.append("| " + " | ".join(str(x) for x in r) + " |")
        with open(p, "w", encoding="utf-8") as fp:
            fp.write("\n".join(L) + "\n")
        self.status.set(f"已导出 {p}")


def selftest() -> int:
    """打包后自检：加载数据库、选芯片、分配引脚、生成 .ioc 文本、构建 GUI。"""
    app = App()
    app.withdraw()
    app.update()
    m = app.mcu
    assert m is not None, "没有默认芯片"
    app._quick("PA9", "USART1_TX")
    app._quick("PC13", "GPIO_Output")
    app.update()
    txt = app.project.to_ioc()
    assert "PA9.Signal=USART1_TX" in txt and "Mcu.Name=" in txt
    print(f"selftest OK: {m.user_name} {m.package} pins={len(m.pins)} mcus={len(app.db.mcus)} "
          f"canvas_items={len(app.canvas.find_all())}")
    app.destroy()
    return 0


def main() -> None:
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    app = App()
    app.mainloop()


if __name__ == "__main__":
    main()
