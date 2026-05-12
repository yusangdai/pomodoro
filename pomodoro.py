import json
import subprocess
import sys
import tkinter as tk
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from pathlib import Path
from tkinter import messagebox, ttk

APP_DIR = Path(__file__).resolve().parent
DATA_FILE = APP_DIR / "pomodoro_data.json"


class Mode(Enum):
    FOCUS = "focus"
    SHORT = "short"
    LONG = "long"


@dataclass(frozen=True)
class ModeSpec:
    label: str
    color: str
    settings_key: str


MODES = {
    Mode.FOCUS: ModeSpec("专注", "#e74c3c", "focus_minutes"),
    Mode.SHORT: ModeSpec("短休息", "#27ae60", "short_break_minutes"),
    Mode.LONG: ModeSpec("长休息", "#2980b9", "long_break_minutes"),
}

DEFAULT_SETTINGS = {
    "focus_minutes": 25,
    "short_break_minutes": 5,
    "long_break_minutes": 15,
    "long_break_every": 4,
    "sound_enabled": True,
    "notification_enabled": True,
}


def today_str():
    return datetime.now().strftime("%Y-%m-%d")


def load_data():
    try:
        with open(DATA_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"settings": DEFAULT_SETTINGS.copy(), "history": []}
    settings = DEFAULT_SETTINGS.copy()
    settings.update(data.get("settings", {}))
    data["settings"] = settings
    data.setdefault("history", [])
    return data


def save_data(data):
    with open(DATA_FILE, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def notify(title, message):
    if sys.platform != "darwin":
        return
    safe_title = title.replace('"', '\\"')
    safe_msg = message.replace('"', '\\"')
    script = f'display notification "{safe_msg}" with title "{safe_title}"'
    try:
        subprocess.Popen(["osascript", "-e", script])
    except OSError:
        pass


def play_sound():
    if sys.platform == "darwin":
        try:
            subprocess.Popen(["afplay", "/System/Library/Sounds/Glass.aiff"])
            return
        except OSError:
            pass
    try:
        sys.stdout.write("\a")
        sys.stdout.flush()
    except OSError:
        pass


class PomodoroApp:
    def __init__(self, root):
        self.root = root
        self.root.title("番茄钟")
        self.root.geometry("420x520")
        self.root.resizable(False, False)
        self.root.configure(bg="#f5f5f5")

        self.data = load_data()
        self.settings = self.data["settings"]

        self.mode = Mode.FOCUS
        self.remaining = self._mode_duration(self.mode) * 60
        self.completed_focus_in_cycle = 0
        self._tick_job = None

        self._build_ui()
        self._update_time()
        self._update_mode()
        self._refresh_status()

    @property
    def running(self):
        return self._tick_job is not None

    def _mode_duration(self, mode):
        return int(self.settings[MODES[mode].settings_key])

    def _stop_tick(self):
        if self._tick_job is not None:
            self.root.after_cancel(self._tick_job)
            self._tick_job = None

    def _build_ui(self):
        header = tk.Frame(self.root, bg="#f5f5f5")
        header.pack(pady=(20, 10))

        self.mode_label = tk.Label(
            header,
            text="",
            font=("Helvetica", 18, "bold"),
            bg="#f5f5f5",
        )
        self.mode_label.pack()

        self.time_label = tk.Label(
            self.root,
            text="",
            font=("Helvetica", 64, "bold"),
            fg="#2c3e50",
            bg="#f5f5f5",
        )
        self.time_label.pack(pady=10)

        task_frame = tk.Frame(self.root, bg="#f5f5f5")
        task_frame.pack(pady=5, padx=30, fill="x")
        tk.Label(
            task_frame, text="当前任务:", font=("Helvetica", 11), bg="#f5f5f5"
        ).pack(anchor="w")
        self.task_entry = tk.Entry(task_frame, font=("Helvetica", 12))
        self.task_entry.pack(fill="x", pady=2)

        controls = tk.Frame(self.root, bg="#f5f5f5")
        controls.pack(pady=15)

        self.start_btn = tk.Button(
            controls,
            text="开始",
            width=8,
            font=("Helvetica", 12, "bold"),
            command=self.toggle,
            fg="white",
            activeforeground="white",
            relief="flat",
        )
        self.start_btn.grid(row=0, column=0, padx=5)

        tk.Button(
            controls,
            text="重置",
            width=8,
            font=("Helvetica", 12),
            command=self.reset,
            relief="flat",
            bg="#bdc3c7",
        ).grid(row=0, column=1, padx=5)

        tk.Button(
            controls,
            text="跳过",
            width=8,
            font=("Helvetica", 12),
            command=self.skip,
            relief="flat",
            bg="#bdc3c7",
        ).grid(row=0, column=2, padx=5)

        mode_frame = tk.Frame(self.root, bg="#f5f5f5")
        mode_frame.pack(pady=5)
        for mode in Mode:
            tk.Button(
                mode_frame,
                text=MODES[mode].label,
                width=8,
                font=("Helvetica", 10),
                command=lambda m=mode: self.switch_mode(m),
                relief="flat",
                bg="#ecf0f1",
            ).pack(side="left", padx=4)

        bottom = tk.Frame(self.root, bg="#f5f5f5")
        bottom.pack(side="bottom", pady=15)
        tk.Button(
            bottom,
            text="设置",
            width=10,
            command=self.open_settings,
            relief="flat",
            bg="#ecf0f1",
        ).grid(row=0, column=0, padx=5)
        tk.Button(
            bottom,
            text="统计",
            width=10,
            command=self.open_stats,
            relief="flat",
            bg="#ecf0f1",
        ).grid(row=0, column=1, padx=5)

        self.status_label = tk.Label(
            self.root,
            text="",
            font=("Helvetica", 10),
            fg="#7f8c8d",
            bg="#f5f5f5",
        )
        self.status_label.pack(side="bottom", pady=(0, 5))

    def _update_time(self):
        minutes, seconds = divmod(self.remaining, 60)
        self.time_label.config(text=f"{minutes:02d}:{seconds:02d}")

    def _update_mode(self):
        spec = MODES[self.mode]
        self.mode_label.config(text=spec.label, fg=spec.color)
        self.start_btn.config(
            text="暂停" if self.running else "开始",
            bg=spec.color,
            activebackground=spec.color,
        )

    def _refresh_status(self):
        today = today_str()
        count = sum(
            1
            for h in self.data["history"]
            if h["mode"] == Mode.FOCUS.value and h["date"] == today
        )
        self.status_label.config(text=f"今日已完成 {count} 个番茄")

    def toggle(self):
        if self.running:
            self._stop_tick()
        else:
            self._tick()
        self._update_mode()

    def _tick(self):
        if self.remaining <= 0:
            self._complete_session()
            return
        self.remaining -= 1
        self._update_time()
        self._tick_job = self.root.after(1000, self._tick)

    def _complete_session(self):
        self._stop_tick()
        finished_mode = self.mode
        task = self.task_entry.get().strip()
        now = datetime.now()
        self.data["history"].append(
            {
                "mode": finished_mode.value,
                "task": task,
                "date": now.strftime("%Y-%m-%d"),
                "time": now.strftime("%H:%M:%S"),
                "duration_minutes": self._mode_duration(finished_mode),
            }
        )
        save_data(self.data)
        self._refresh_status()

        if self.settings["sound_enabled"]:
            play_sound()
        if self.settings["notification_enabled"]:
            notify("番茄钟", f"{MODES[finished_mode].label}时间结束!")

        self.switch_mode(self._next_mode(finished_mode), auto=True)

    def _next_mode(self, finished_mode):
        if finished_mode is not Mode.FOCUS:
            return Mode.FOCUS
        self.completed_focus_in_cycle += 1
        every = max(1, int(self.settings.get("long_break_every", 4)))
        if self.completed_focus_in_cycle % every == 0:
            return Mode.LONG
        return Mode.SHORT

    def switch_mode(self, mode, auto=False):
        if self.running and not auto:
            if not messagebox.askyesno("切换模式", "计时正在进行,确定要切换吗?"):
                return
        self._stop_tick()
        if not auto:
            self.completed_focus_in_cycle = 0
        self.mode = mode
        self.remaining = self._mode_duration(mode) * 60
        self._update_time()
        self._update_mode()

    def reset(self):
        self._stop_tick()
        self.remaining = self._mode_duration(self.mode) * 60
        self._update_time()
        self._update_mode()

    def skip(self):
        if not messagebox.askyesno("跳过", "确定要跳过当前阶段吗?"):
            return
        self.remaining = 0
        self._complete_session()

    def apply_settings(self, new_settings):
        self.settings.update(new_settings)
        save_data(self.data)
        if not self.running:
            self.remaining = self._mode_duration(self.mode) * 60
            self._update_time()
            self._update_mode()

    def open_settings(self):
        SettingsDialog(self.root, self)

    def open_stats(self):
        StatsDialog(self.root, self)


class SettingsDialog(tk.Toplevel):
    SPIN_ROWS = [
        ("专注时长 (分钟)", "focus_minutes", 1, 180),
        ("短休息 (分钟)", "short_break_minutes", 1, 60),
        ("长休息 (分钟)", "long_break_minutes", 1, 60),
        ("每几个番茄长休息", "long_break_every", 1, 12),
    ]
    CHECK_ROWS = [
        ("启用声音提醒", "sound_enabled"),
        ("启用系统通知", "notification_enabled"),
    ]

    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.title("设置")
        self.geometry("320x320")
        self.resizable(False, False)
        self.configure(bg="#f5f5f5")
        self.transient(parent)
        self.grab_set()

        s = app.settings
        self.vars = {}
        for i, (label, key, lo, hi) in enumerate(self.SPIN_ROWS):
            self.vars[key] = tk.IntVar(value=s[key])
            tk.Label(
                self, text=label, bg="#f5f5f5", font=("Helvetica", 11)
            ).grid(row=i, column=0, sticky="w", padx=20, pady=8)
            tk.Spinbox(
                self,
                from_=lo,
                to=hi,
                textvariable=self.vars[key],
                width=6,
                font=("Helvetica", 11),
            ).grid(row=i, column=1, padx=10, pady=8)

        offset = len(self.SPIN_ROWS)
        for i, (label, key) in enumerate(self.CHECK_ROWS):
            self.vars[key] = tk.BooleanVar(value=s[key])
            tk.Checkbutton(
                self,
                text=label,
                variable=self.vars[key],
                bg="#f5f5f5",
                font=("Helvetica", 11),
            ).grid(row=offset + i, column=0, columnspan=2, sticky="w", padx=20, pady=4)

        btns = tk.Frame(self, bg="#f5f5f5")
        btns.grid(row=offset + len(self.CHECK_ROWS), column=0, columnspan=2, pady=15)
        tk.Button(btns, text="保存", width=8, command=self._save).grid(
            row=0, column=0, padx=5
        )
        tk.Button(btns, text="取消", width=8, command=self.destroy).grid(
            row=0, column=1, padx=5
        )

    def _save(self):
        try:
            new_settings = {k: v.get() for k, v in self.vars.items()}
        except tk.TclError:
            messagebox.showerror("错误", "请输入有效数字", parent=self)
            return
        for _, key, _, _ in self.SPIN_ROWS:
            if new_settings[key] < 1:
                messagebox.showerror("错误", "数值必须大于 0", parent=self)
                return
        self.app.apply_settings(new_settings)
        self.destroy()


class StatsDialog(tk.Toplevel):
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.title("统计")
        self.geometry("480x420")
        self.configure(bg="#f5f5f5")
        self.transient(parent)
        self.grab_set()

        today = today_str()
        focus_value = Mode.FOCUS.value
        today_count = 0
        total_count = 0
        total_minutes = 0
        task_counter = Counter()
        for h in app.data["history"]:
            if h["mode"] != focus_value:
                continue
            total_count += 1
            total_minutes += h.get("duration_minutes", 0)
            if h["date"] == today:
                today_count += 1
            task_counter[h.get("task") or "(未命名)"] += 1

        summary = tk.Frame(self, bg="#f5f5f5")
        summary.pack(fill="x", padx=20, pady=15)
        tk.Label(
            summary,
            text=f"今日: {today_count} 个番茄",
            font=("Helvetica", 13, "bold"),
            bg="#f5f5f5",
        ).pack(anchor="w")
        tk.Label(
            summary,
            text=f"累计: {total_count} 个番茄 ({total_minutes} 分钟)",
            font=("Helvetica", 12),
            bg="#f5f5f5",
        ).pack(anchor="w", pady=3)

        tk.Label(
            self,
            text="按任务汇总:",
            font=("Helvetica", 11, "bold"),
            bg="#f5f5f5",
        ).pack(anchor="w", padx=20)

        tree_frame = tk.Frame(self)
        tree_frame.pack(fill="both", expand=True, padx=20, pady=10)
        tree = ttk.Treeview(
            tree_frame, columns=("count",), show="tree headings", height=8
        )
        tree.heading("#0", text="任务")
        tree.heading("count", text="番茄数")
        tree.column("#0", width=300)
        tree.column("count", width=80, anchor="center")
        for name, count in task_counter.most_common():
            tree.insert("", "end", text=name, values=(count,))
        scroll = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        tree.pack(side="left", fill="both", expand=True)
        scroll.pack(side="right", fill="y")

        btns = tk.Frame(self, bg="#f5f5f5")
        btns.pack(pady=10)
        tk.Button(btns, text="清空历史", command=self._clear).grid(
            row=0, column=0, padx=5
        )
        tk.Button(btns, text="关闭", command=self.destroy).grid(
            row=0, column=1, padx=5
        )

    def _clear(self):
        if not messagebox.askyesno(
            "确认", "确定要清空所有历史记录吗?", parent=self
        ):
            return
        self.app.data["history"] = []
        save_data(self.app.data)
        self.app._refresh_status()
        self.destroy()


def main():
    root = tk.Tk()
    PomodoroApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
