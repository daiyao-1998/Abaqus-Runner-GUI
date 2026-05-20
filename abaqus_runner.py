import tkinter as tk
from tkinter import filedialog, messagebox, ttk
import subprocess
import os
import threading
import queue
import sys
import uuid

class Job:
    def __init__(self, job_id, name, out_dir, abaqus_cmd, inp_file, cpus, memory, double_precision):
        self.job_id = job_id
        self.name = name
        self.out_dir = out_dir
        self.abaqus_cmd = abaqus_cmd
        self.inp_file = inp_file
        self.cpus = cpus
        self.memory = memory
        self.double_precision = double_precision
        self.status = "Starting"
        self.process = None
        self.log_lines = []

class AbaqusRunnerApp:
    def __init__(self, root):
        self.root = root
        self.root.title("Abaqus 多任务提交与监控工具")
        self.root.geometry("1100x750")
        self.root.minsize(800, 600)

        # 数据结构
        self.jobs = {}  # job_id -> Job object
        self.log_queue = queue.Queue()
        self.current_selected_job_id = None

        self._create_widgets()
        self._start_log_monitor()

        # 启动定时刷新
        self.root.after(2000, self.auto_refresh_files)

    def _create_widgets(self):
        # 主分隔面板
        paned = ttk.PanedWindow(self.root, orient=tk.VERTICAL)
        paned.pack(fill=tk.BOTH, expand=True, padx=10, pady=10)

        # ==================== 顶部区域 ====================
        top_frame = ttk.Frame(paned)
        paned.add(top_frame, weight=1)

        # 1. 顶部左侧：配置区域
        config_frame = ttk.LabelFrame(top_frame, text="任务配置与提交", padding=(10, 10))
        config_frame.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 5))

        ttk.Label(config_frame, text="Abaqus 命令:").grid(row=0, column=0, sticky=tk.W, pady=3)
        self.abaqus_cmd_var = tk.StringVar(value="abaqus")
        ttk.Entry(config_frame, textvariable=self.abaqus_cmd_var, width=35).grid(row=0, column=1, padx=5, pady=3, sticky=tk.EW)
        ttk.Button(config_frame, text="浏览...", command=self.browse_abaqus_cmd).grid(row=0, column=2, padx=5, pady=3)

        ttk.Label(config_frame, text="INP 文件:").grid(row=1, column=0, sticky=tk.W, pady=3)
        self.inp_path_var = tk.StringVar()
        ttk.Entry(config_frame, textvariable=self.inp_path_var, width=35).grid(row=1, column=1, padx=5, pady=3, sticky=tk.EW)
        ttk.Button(config_frame, text="浏览...", command=self.browse_inp).grid(row=1, column=2, padx=5, pady=3)

        ttk.Label(config_frame, text="输出目录:").grid(row=2, column=0, sticky=tk.W, pady=3)
        self.out_dir_var = tk.StringVar()
        ttk.Entry(config_frame, textvariable=self.out_dir_var, width=35).grid(row=2, column=1, padx=5, pady=3, sticky=tk.EW)
        ttk.Button(config_frame, text="浏览...", command=self.browse_out_dir).grid(row=2, column=2, padx=5, pady=3)

        ttk.Label(config_frame, text="求解核数:").grid(row=3, column=0, sticky=tk.W, pady=3)
        self.cpus_var = tk.StringVar(value="4")
        ttk.Spinbox(config_frame, from_=1, to=256, textvariable=self.cpus_var, width=10).grid(row=3, column=1, sticky=tk.W, padx=5, pady=3)

        ttk.Label(config_frame, text="内存分配:").grid(row=4, column=0, sticky=tk.W, pady=3)
        self.memory_var = tk.StringVar(value="90%")
        ttk.Entry(config_frame, textvariable=self.memory_var, width=15).grid(row=4, column=1, sticky=tk.W, padx=5, pady=3)
        ttk.Label(config_frame, text="(如: 90%, 8192mb)").grid(row=4, column=1, sticky=tk.W, padx=120, pady=3)

        self.double_precision_var = tk.BooleanVar(value=False)
        ttk.Checkbutton(
            config_frame, 
            text="双精度 (Double Precision)", 
            variable=self.double_precision_var
        ).grid(row=5, column=1, sticky=tk.W, padx=5, pady=5, columnspan=2)

        # 按钮
        btn_frame = ttk.Frame(config_frame)
        btn_frame.grid(row=6, column=0, columnspan=3, pady=10)
        ttk.Button(btn_frame, text="提交任务 (Run)", command=self.submit_job, width=15).pack(side=tk.LEFT, padx=10)
        ttk.Button(btn_frame, text="终止选中任务", command=self.stop_selected_jobs, width=15).pack(side=tk.LEFT, padx=10)

        # 2. 顶部右侧：作业列表
        list_frame = ttk.LabelFrame(top_frame, text="作业列表 (支持多选，右键更多操作)", padding=(5, 5))
        list_frame.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(5, 0))

        columns = ("id", "name", "status", "dir")
        # 修改 selectmode 为 extended 支持多选
        self.tree = ttk.Treeview(list_frame, columns=columns, show="headings", selectmode="extended")
        self.tree.heading("id", text="ID")
        self.tree.heading("name", text="作业名称")
        self.tree.heading("status", text="状态")
        self.tree.heading("dir", text="输出目录")
        
        self.tree.column("id", width=60, anchor=tk.CENTER)
        self.tree.column("name", width=120)
        self.tree.column("status", width=150, anchor=tk.CENTER)
        self.tree.column("dir", width=250)

        tree_scroll = ttk.Scrollbar(list_frame, orient=tk.VERTICAL, command=self.tree.yview)
        self.tree.configure(yscroll=tree_scroll.set)
        self.tree.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        tree_scroll.pack(side=tk.RIGHT, fill=tk.Y)

        # 绑定事件
        self.tree.bind("<<TreeviewSelect>>", self.on_job_select)
        
        # 增加右键菜单
        self.context_menu = tk.Menu(self.tree, tearoff=0)
        self.context_menu.add_command(label="终止任务 (Terminate)", command=self.stop_selected_jobs)
        self.context_menu.add_command(label="重新提交 (Resubmit)", command=self.resubmit_jobs)
        self.context_menu.add_separator()
        self.context_menu.add_command(label="删除记录 (Delete)", command=self.delete_jobs)
        self.tree.bind("<Button-3>", self.show_context_menu)

        # ==================== 底部区域 ====================
        bottom_frame = ttk.Frame(paned)
        paned.add(bottom_frame, weight=2)

        self.notebook = ttk.Notebook(bottom_frame)
        self.notebook.pack(fill=tk.BOTH, expand=True)
        self.notebook.bind("<<NotebookTabChanged>>", self.on_tab_change)

        # Tab 1: 终端日志
        self.tab_log = ttk.Frame(self.notebook)
        self.notebook.add(self.tab_log, text="终端日志 (Interactive)")
        self.text_log = tk.Text(self.tab_log, wrap=tk.WORD, state=tk.DISABLED, bg="#1e1e1e", fg="#d4d4d4", font=("Consolas", 10))
        self.text_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._add_scrollbar(self.tab_log, self.text_log)

        # Tab 2: STA 文件
        self.tab_sta, self.text_sta = self._create_file_tab("STA 文件 (状态)")
        # Tab 3: MSG 文件
        self.tab_msg, self.text_msg = self._create_file_tab("MSG 文件 (信息)")
        # Tab 4: DAT 文件
        self.tab_dat, self.text_dat = self._create_file_tab("DAT 文件 (数据)")

    def _create_file_tab(self, title):
        frame = ttk.Frame(self.notebook)
        self.notebook.add(frame, text=title)
        
        toolbar = ttk.Frame(frame)
        toolbar.pack(fill=tk.X, padx=2, pady=2)
        ttk.Button(toolbar, text="立即刷新", command=self.refresh_current_tab_file).pack(side=tk.LEFT, padx=5)
        ttk.Label(toolbar, text="(选中运行中的作业时，每2秒会自动刷新文件)").pack(side=tk.LEFT, padx=5)

        text_widget = tk.Text(frame, wrap=tk.NONE, state=tk.DISABLED, bg="#ffffff", fg="#000000", font=("Consolas", 10))
        text_widget.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._add_scrollbar(frame, text_widget, horizontal=True)
        
        return frame, text_widget

    def _add_scrollbar(self, parent, text_widget, horizontal=False):
        v_scroll = ttk.Scrollbar(parent, orient=tk.VERTICAL, command=text_widget.yview)
        v_scroll.pack(side=tk.RIGHT, fill=tk.Y)
        text_widget.configure(yscrollcommand=v_scroll.set)
        
        if horizontal:
            h_scroll = ttk.Scrollbar(parent, orient=tk.HORIZONTAL, command=text_widget.xview)
            h_scroll.pack(side=tk.BOTTOM, fill=tk.X)
            text_widget.configure(xscrollcommand=h_scroll.set)

    # --- 交互事件 ---
    def browse_abaqus_cmd(self):
        file_path = filedialog.askopenfilename(
            title="选择 Abaqus 执行文件",
            filetypes=[("Batch Files", "*.bat"), ("Executable", "*.exe"), ("All Files", "*.*")]
        )
        if file_path:
            self.abaqus_cmd_var.set(file_path)

    def browse_inp(self):
        file_path = filedialog.askopenfilename(
            title="选择 Abaqus INP 文件",
            filetypes=[("Abaqus Input Files", "*.inp"), ("All Files", "*.*")]
        )
        if file_path:
            self.inp_path_var.set(file_path)
            if not self.out_dir_var.get():
                self.out_dir_var.set(os.path.dirname(file_path))

    def browse_out_dir(self):
        dir_path = filedialog.askdirectory(title="选择结果输出目录")
        if dir_path:
            self.out_dir_var.set(dir_path)

    def on_job_select(self, event):
        selected = self.tree.selection()
        if not selected:
            self.current_selected_job_id = None
            return
        
        # 多选时，默认展示最后一个选中的作业详情
        job_id = self.tree.item(selected[-1], "values")[0]
        self.current_selected_job_id = job_id
        
        self.refresh_log_view()
        self.refresh_current_tab_file()

    def on_tab_change(self, event):
        self.refresh_current_tab_file()

    def show_context_menu(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            # 如果右击的项不在已选中的列表中，则单独选中它
            if item not in self.tree.selection():
                self.tree.selection_set(item)
                self.on_job_select(None)
            self.context_menu.post(event.x_root, event.y_root)

    # --- 批量与右键菜单功能 ---
    def resubmit_jobs(self):
        selected = self.tree.selection()
        if not selected:
            return
            
        for item_id in selected:
            job_id = self.tree.item(item_id, "values")[0]
            job = self.jobs.get(job_id)
            if not job:
                continue
            
            if job.status == "Running":
                self.log_queue.put((job_id, "\n[警告] 该作业正在运行中，无法重新提交，请先终止！\n"))
                continue
                
            # 清空旧日志并更新UI
            job.log_lines = []
            if self.current_selected_job_id == job_id:
                self._update_text_widget(self.text_log, "")
                
            self.update_job_status(job_id, item_id, "Starting")
            
            threading.Thread(
                target=self._run_abaqus_thread, 
                args=(job_id, item_id, job.abaqus_cmd, job.inp_file, job.out_dir, job.cpus, job.memory, job.double_precision), 
                daemon=True
            ).start()

    def delete_jobs(self):
        selected = self.tree.selection()
        if not selected:
            return
            
        running_jobs = []
        for item_id in selected:
            job_id = self.tree.item(item_id, "values")[0]
            job = self.jobs.get(job_id)
            if job and job.status == "Running":
                running_jobs.append(job.name)
                
        if running_jobs:
            messagebox.showwarning("提示", f"以下作业正在运行中，请先终止后再删除：\n{', '.join(running_jobs)}")
            return
            
        for item_id in selected:
            job_id = self.tree.item(item_id, "values")[0]
            self.tree.delete(item_id)
            if job_id in self.jobs:
                del self.jobs[job_id]
                
            if self.current_selected_job_id == job_id:
                self.current_selected_job_id = None
                self._update_text_widget(self.text_log, "")
                self._update_text_widget(self.text_sta, "")
                self._update_text_widget(self.text_msg, "")
                self._update_text_widget(self.text_dat, "")

    def stop_selected_jobs(self):
        selected = self.tree.selection()
        if not selected:
            messagebox.showwarning("提示", "请先在列表中选中要终止的作业！")
            return
            
        for item_id in selected:
            job_id = self.tree.item(item_id, "values")[0]
            job = self.jobs.get(job_id)
            
            if job and job.process and job.status == "Running":
                self.log_queue.put((job_id, "\n--- 正在尝试终止任务... ---\n"))
                try:
                    subprocess.run(['taskkill', '/F', '/T', '/PID', str(job.process.pid)], capture_output=True)
                except Exception as e:
                    self.log_queue.put((job_id, f"终止进程时出错: {e}\n"))

    # --- 核心业务逻辑 ---
    def submit_job(self):
        abaqus_cmd = self.abaqus_cmd_var.get().strip()
        inp_file = self.inp_path_var.get().strip()
        out_dir = self.out_dir_var.get().strip()
        cpus = self.cpus_var.get().strip()
        memory = self.memory_var.get().strip()

        if not abaqus_cmd or not inp_file or not out_dir:
            messagebox.showerror("错误", "请检查Abaqus命令、INP文件和输出目录是否填写完整！")
            return
        if not os.path.exists(inp_file):
            messagebox.showerror("错误", "选中的 INP 文件不存在！")
            return
            
        job_name = os.path.splitext(os.path.basename(inp_file))[0]
        job_id = str(uuid.uuid4())[:6]
        
        # 在UI列表中插入
        item_id = self.tree.insert("", tk.END, values=(job_id, job_name, "Starting", out_dir))
        
        double_precision = self.double_precision_var.get()
        job = Job(job_id, job_name, out_dir, abaqus_cmd, inp_file, cpus, memory, double_precision)
        self.jobs[job_id] = job
        
        # 启动线程
        threading.Thread(
            target=self._run_abaqus_thread, 
            args=(job_id, item_id, abaqus_cmd, inp_file, out_dir, cpus, memory, double_precision), 
            daemon=True
        ).start()

    def _run_abaqus_thread(self, job_id, item_id, abaqus_cmd, inp_file, out_dir, cpus, memory, double_precision):
        job = self.jobs[job_id]
        self.update_job_status(job_id, item_id, "Running")
        
        inp_file_quoted = f'"{inp_file}"'
        cmd = [
            f'"{abaqus_cmd}"',
            f"job={job.name}",
            f"input={inp_file_quoted}",
            f"cpus={cpus}",
            "interactive",
            "ask_delete=OFF"
        ]

        if memory:
            cmd.append(f"memory={memory}")
        if double_precision:
            cmd.append("double=both")

        cmd_str = " ".join(cmd)

        self.log_queue.put((job_id, f"--- 开始运行任务: {job.name} ---\n"))
        self.log_queue.put((job_id, f"工作目录: {out_dir}\n"))
        self.log_queue.put((job_id, f"执行命令: {cmd_str}\n\n"))

        job_status = "Completed"

        try:
            env = os.environ.copy()
            env["PYTHONUNBUFFERED"] = "1"

            process = subprocess.Popen(
                cmd_str,
                cwd=out_dir,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                env=env,
                shell=True
            )
            job.process = process

            for line in process.stdout:
                self.log_queue.put((job_id, line))
                line_upper = line.upper()
                
                # 智能识别 Abaqus 输出中的状态关键字
                if "ABORTED" in line_upper:
                    job_status = "Aborted (报错/不收敛)"
                elif "EXITED WITH AN ERROR" in line_upper or "FATAL ERROR" in line_upper:
                    job_status = "Error (执行出错)"

            process.wait()

            if process.returncode != 0 and job_status == "Completed":
                job_status = f"Error (返回码异常: {process.returncode})"

            if job_status == "Completed":
                self.log_queue.put((job_id, f"\n--- 任务成功完成！ ---\n"))
            else:
                self.log_queue.put((job_id, f"\n--- 任务异常结束: {job_status} ---\n"))

            self.update_job_status(job_id, item_id, job_status)

        except Exception as e:
            self.log_queue.put((job_id, f"\n执行过程中发生错误:\n{str(e)}\n"))
            self.update_job_status(job_id, item_id, "Error")
        finally:
            job.process = None

    def update_job_status(self, job_id, item_id, status):
        job = self.jobs.get(job_id)
        if job:
            job.status = status
        try:
            self.root.after(0, lambda: self.tree.set(item_id, "status", status))
        except:
            pass

    # --- 视图与刷新逻辑 ---
    def _start_log_monitor(self):
        try:
            while True:
                job_id, msg = self.log_queue.get_nowait()
                job = self.jobs.get(job_id)
                if job:
                    job.log_lines.append(msg)
                    # 限制内存占用，保留最后 5000 行
                    if len(job.log_lines) > 5000:
                        job.log_lines = job.log_lines[-5000:]
                        
                    # 如果当前正在查看这个作业的日志，实时追加
                    if self.current_selected_job_id == job_id:
                        self.text_log.config(state=tk.NORMAL)
                        at_bottom = (self.text_log.yview()[1] == 1.0)
                        self.text_log.insert(tk.END, msg)
                        if at_bottom:
                            self.text_log.see(tk.END)
                        self.text_log.config(state=tk.DISABLED)
        except queue.Empty:
            pass
        finally:
            self.root.after(100, self._start_log_monitor)

    def refresh_log_view(self):
        if not self.current_selected_job_id:
            self._update_text_widget(self.text_log, "")
            return
            
        job = self.jobs.get(self.current_selected_job_id)
        if job:
            content = "".join(job.log_lines)
            self._update_text_widget(self.text_log, content, auto_scroll=True)

    def auto_refresh_files(self):
        if self.current_selected_job_id:
            job = self.jobs.get(self.current_selected_job_id)
            # 只有在运行中或者刚切换时才频繁刷新
            if job and job.status == "Running":
                self.refresh_current_tab_file()
        self.root.after(2000, self.auto_refresh_files)

    def refresh_current_tab_file(self):
        if not self.current_selected_job_id:
            return
            
        job = self.jobs.get(self.current_selected_job_id)
        if not job:
            return

        current_tab_idx = self.notebook.index(self.notebook.select())
        base_path = os.path.join(job.out_dir, job.name)
        
        # 0: log, 1: sta, 2: msg, 3: dat
        if current_tab_idx == 1:
            self._load_file_content(base_path + ".sta", self.text_sta)
        elif current_tab_idx == 2:
            self._load_file_content(base_path + ".msg", self.text_msg)
        elif current_tab_idx == 3:
            self._load_file_content(base_path + ".dat", self.text_dat)

    def _load_file_content(self, filepath, text_widget):
        if not os.path.exists(filepath):
            self._update_text_widget(text_widget, f"等待文件生成: {filepath}\n(如果作业刚提交，请稍候...)")
            return
            
        try:
            file_size = os.path.getsize(filepath)
            max_size = 3 * 1024 * 1024 # 限制读取最后 3MB，防止卡死 UI
            
            with open(filepath, 'r', encoding='utf-8', errors='replace') as f:
                if file_size > max_size:
                    f.seek(file_size - max_size)
                    content = f"\n... [文件过大，仅显示最后 3MB 内容] ...\n\n" + f.read()
                else:
                    content = f.read()
            self._update_text_widget(text_widget, content, auto_scroll=True)
        except Exception as e:
            self._update_text_widget(text_widget, f"读取文件出错:\n{str(e)}")

    def _update_text_widget(self, widget, content, auto_scroll=False):
        widget.config(state=tk.NORMAL)
        
        # 记录当前滚动条位置 (0.0 到 1.0 的元组)
        current_yview = widget.yview()
        
        at_bottom = False
        if current_yview[1] == 1.0:
            at_bottom = True

        widget.delete(1.0, tk.END)
        widget.insert(tk.END, content)
        
        # 恢复滚动逻辑：如果在最底部，则滚动到最新；否则恢复到刚才浏览的位置
        if auto_scroll and at_bottom:
            widget.see(tk.END)
        else:
            widget.yview_moveto(current_yview[0])
            
        widget.config(state=tk.DISABLED)

if __name__ == "__main__":
    root = tk.Tk()
    app = AbaqusRunnerApp(root)
    root.mainloop()
