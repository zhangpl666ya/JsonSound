// JsonSound.exe：把「听音」和「编曲」合并成一个统一的桌面窗口程序（Win11 无边框融合标题栏 + WebView2 原生外壳）。
// 首页支持在「听音」「编曲」两个标签间切换；拖入或命令行传入音频走听音，传入 .json 走编曲。
// 改了这里要重新做：跑同一个文件夹里的 做程序.ps1
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Drawing;
using System.IO;
using System.IO.Pipes;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

class Window : Form {
    static readonly string Me = Path.GetFileNameWithoutExtension(Application.ExecutablePath), Here = AppDomain.CurrentDomain.BaseDirectory;
    static readonly string Data = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData), "听音改片");
    static readonly string Covers = Path.Combine(Data, "封面"), PlaceFile = Path.Combine(Data, Me + ".窗口.txt");
    static readonly Color Desk = Color.FromArgb(0xf5, 0xf6, 0xf8);

    const int WM_NCCALCSIZE = 0x0083;
    const int WM_NCHITTEST = 0x0084;
    const int WM_NCLBUTTONDOWN = 0x00A1;
    const int HTCAPTION = 2;
    const int HTLEFT = 10, HTRIGHT = 11, HTTOP = 12, HTTOPLEFT = 13, HTTOPRIGHT = 14, HTBOTTOM = 15, HTBOTTOMLEFT = 16, HTBOTTOMRIGHT = 17;
    const int SM_CXFRAME = 32, SM_CXPADDEDBORDER = 92;

    [StructLayout(LayoutKind.Sequential)] struct RECT { public int Left, Top, Right, Bottom; }
    [StructLayout(LayoutKind.Sequential)] struct NCCALCSIZE_PARAMS { public RECT rgrc0, rgrc1, rgrc2; public IntPtr lppos; }
    [StructLayout(LayoutKind.Sequential)] struct MARGINS { public int Left, Right, Top, Bottom; }

    const string SingleInstanceMutexName = "JsonSound_SingleInstance_Mutex_v1";
    const string SingleInstancePipeName = "JsonSound_SingleInstance_Pipe_v1";

    [DllImport("user32.dll")] static extern bool SetProcessDpiAwarenessContext(IntPtr how);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    [DllImport("user32.dll")] static extern bool AllowSetForegroundWindow(int dwProcessId);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsZoomed(IntPtr h);
    [DllImport("user32.dll")] static extern bool ShowWindow(IntPtr h, int how);
    [DllImport("user32.dll")] static extern bool ReleaseCapture();
    [DllImport("user32.dll")] static extern IntPtr SendMessage(IntPtr hWnd, int msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")] static extern int GetSystemMetrics(int nIndex);
    [DllImport("dwmapi.dll")] static extern int DwmSetWindowAttribute(IntPtr h, int what, ref int value, int size);
    [DllImport("dwmapi.dll")] static extern int DwmExtendFrameIntoClientArea(IntPtr h, ref MARGINS pMarInset);

    readonly WebView2 web = new WebView2();
    readonly Label wait = new Label();
    readonly Button pick = new Button();
    readonly float scale;
    readonly CancellationTokenSource pipeCts = new CancellationTokenSource();
    int turn; bool busy; string now; string opening; string mode = "听音"; bool lastMaximized;
    bool pipeStarted; bool webReady; string queuedPath;
    Process activeProc;

    public class Past { public string 路径 { get; set; } public long 时 { get; set; } public string 说 { get; set; } public string 图 { get; set; } public string 认 { get; set; } }
    static readonly JavaScriptSerializer json = new JavaScriptSerializer { MaxJsonLength = 1 << 26 };
    static string RecentPath(string kind) { return Path.Combine(Data, kind + ".最近.json"); }
    static List<Past> Recent(string kind) { try { return json.Deserialize<List<Past>>(File.ReadAllText(RecentPath(kind))) ?? new List<Past>(); } catch { return new List<Past>(); } }
    static void Keep(string kind, List<Past> all) { File.WriteAllText(RecentPath(kind), "[\n" + string.Join(",\n", all.Take(60).Select(json.Serialize)) + "\n]"); }
    static bool Same(string a, string b) { return string.Equals(a, b, StringComparison.OrdinalIgnoreCase); }
    static Past Touch(List<Past> all, string file) {
        var x = all.FirstOrDefault(p => Same(p.路径, file)) ?? new Past(); all.Remove(x); all.Insert(0, x);
        x.路径 = file; x.时 = DateTimeOffset.Now.ToUnixTimeMilliseconds(); return x;
    }
    static string KindOf(string file) {
        var ext = Path.GetExtension(file).ToLowerInvariant();
        if (ext == ".json") return Path.GetFileName(file).EndsWith(".谱.json", StringComparison.OrdinalIgnoreCase) ? "听音" : "编曲";
        return "听音";
    }

    // Injected on every page (首页 / 听音 / 编曲) to provide a unified, airy frameless drag strip & minimalist window buttons
    static readonly string FramelessChromeScript = @"
(function(){
  if (!window.chrome || !window.chrome.webview || window.__jsonsoundChromeInit) return;
  window.__jsonsoundChromeInit = true;
  const host = window.chrome.webview;

  const svgMin = '<svg width=""10"" height=""10"" viewBox=""0 0 10 10"" fill=""none""><path d=""M1.5 5H8.5"" stroke=""currentColor"" stroke-width=""1.25"" stroke-linecap=""round""/></svg>';
  const svgMax = '<svg width=""10"" height=""10"" viewBox=""0 0 10 10"" fill=""none""><rect x=""1.75"" y=""1.75"" width=""6.5"" height=""6.5"" rx=""1.2"" stroke=""currentColor"" stroke-width=""1.2""/></svg>';
  const svgRestore = '<svg width=""10"" height=""10"" viewBox=""0 0 10 10"" fill=""none""><rect x=""1.5"" y=""3"" width=""5.5"" height=""5.5"" rx=""1"" stroke=""currentColor"" stroke-width=""1.15""/><path d=""M3.5 3V2.2C3.5 1.81 3.81 1.5 4.2 1.5H7.8C8.19 1.5 8.5 1.81 8.5 2.2V5.8C8.5 6.19 8.19 6.5 7.8 6.5H7"" stroke=""currentColor"" stroke-width=""1.15"" stroke-linecap=""round""/></svg>';
  const svgClose = '<svg width=""10"" height=""10"" viewBox=""0 0 10 10"" fill=""none""><path d=""M2 2L8 8M8 2L2 8"" stroke=""currentColor"" stroke-width=""1.25"" stroke-linecap=""round""/></svg>';

  function mount() {
    if (document.getElementById('jsonsound-chrome')) return;
    const style = document.createElement('style');
    style.textContent = `
      #jsonsound-chrome {
        position: fixed;
        top: 0; left: 0; right: 0;
        height: 36px;
        z-index: 99999;
        display: flex;
        align-items: center;
        justify-content: space-between;
        padding: 0 8px 0 12px;
        pointer-events: auto;
        user-select: none;
        background: transparent;
      }
      #jsonsound-chrome .jc-left {
        display: flex;
        align-items: center;
        gap: 8px;
        min-width: 0;
      }
      #jsonsound-chrome .jc-left .home {
        display: inline-flex;
        align-items: center;
        gap: 3px;
        height: 26px;
        padding: 0 10px 0 6px;
        border: 0;
        border-radius: 7px;
        background: transparent;
        color: #475569;
        font-size: 12.5px;
        font-weight: 500;
        cursor: pointer;
        transition: background-color 0.14s ease, color 0.14s ease;
      }
      #jsonsound-chrome .jc-left .home svg {
        width: 15px;
        height: 15px;
        fill: currentColor;
      }
      #jsonsound-chrome .jc-left .home:hover {
        background: rgba(22, 32, 44, 0.07);
        color: #111827;
      }
      #jsonsound-chrome .jc-crumb {
        font-size: 11.5px;
        color: #94a3b8;
        letter-spacing: 0.01em;
        pointer-events: none;
      }
      #jsonsound-chrome .jc-btns {
        display: flex;
        align-items: center;
        gap: 2px;
      }
      #jsonsound-chrome button.jc-btn {
        width: 30px;
        height: 28px;
        padding: 0;
        border: 0;
        border-radius: 7px;
        background: transparent;
        color: #94a3b8;
        display: inline-flex;
        align-items: center;
        justify-content: center;
        cursor: pointer;
        transition: background-color 0.14s ease, color 0.14s ease;
      }
      #jsonsound-chrome button.jc-btn svg {
        width: 10px;
        height: 10px;
        fill: none;
      }
      #jsonsound-chrome button.jc-btn:hover {
        background: rgba(22, 32, 44, 0.07);
        color: #16202c;
      }
      #jsonsound-chrome button.jc-btn.jc-close:hover {
        background: #ef4444;
        color: #ffffff;
      }
      body.jsonsound-subpage {
        padding-top: 38px !important;
      }
      body.jsonsound-home main {
        padding-top: 42px !important;
      }
    `;
    document.head.appendChild(style);

    const isHome = !!document.querySelector('main .topbar');
    const isSub = !isHome && !!document.querySelector('header.card');
    if (isHome) {
      document.body.classList.add('jsonsound-home');
    } else if (isSub) {
      document.body.classList.add('jsonsound-subpage');
    }

    const bar = document.createElement('div');
    bar.id = 'jsonsound-chrome';
    bar.innerHTML = '<div class=""jc-left""></div><div class=""jc-btns"">'
      + '<button class=""jc-btn"" data-act=""min"" title=""最小化"">' + svgMin + '</button>'
      + '<button class=""jc-btn"" data-act=""max"" title=""最大化"">' + svgMax + '</button>'
      + '<button class=""jc-btn jc-close"" data-act=""close"" title=""关闭"">' + svgClose + '</button>'
      + '</div>';

    if (isSub) {
      const leftSlot = bar.querySelector('.jc-left');
      const homeBtn = document.querySelector('header.card .home');
      if (homeBtn && leftSlot) {
        homeBtn.hidden = false;
        leftSlot.appendChild(homeBtn);
        const crumb = document.createElement('span');
        crumb.className = 'jc-crumb';
        crumb.textContent = document.getElementById('arr') ? 'JsonSound · 编曲' : 'JsonSound · 听音';
        leftSlot.appendChild(crumb);
      }
    }

    bar.addEventListener('pointerdown', (e) => {
      if (e.button !== 0) return;
      if (e.target.closest('button')) return;
      if (e.detail === 2) host.postMessage({ type: 'window-maximize' });
      else host.postMessage({ type: 'window-drag' });
    });

    const btnMin = bar.querySelector('[data-act=""min""]');
    const btnMax = bar.querySelector('[data-act=""max""]');
    const btnClose = bar.querySelector('[data-act=""close""]');
    btnMin.onclick = () => host.postMessage({ type: 'window-minimize' });
    btnMax.onclick = () => host.postMessage({ type: 'window-maximize' });
    btnClose.onclick = () => host.postMessage({ type: 'window-close' });

    host.addEventListener('message', (ev) => {
      const d = ev.data;
      if (d && d.type === 'window-state') {
        btnMax.innerHTML = d.maximized ? svgRestore : svgMax;
        btnMax.title = d.maximized ? '还原窗口' : '最大化';
      }
    });

    document.body.appendChild(bar);
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', mount);
  else mount();
})();
";

    static string ResolveCliPath(string[] args) {
        if (args == null || args.Length == 0 || string.IsNullOrWhiteSpace(args[0])) return "";
        try { return Path.GetFullPath(args[0]); }
        catch { return args[0]; }
    }

    static void SendToRunningInstance(string path) {
        try { AllowSetForegroundWindow(-1); } catch { }
        try {
            using (var client = new NamedPipeClientStream(".", SingleInstancePipeName, PipeDirection.Out)) {
                client.Connect(3000);
                using (var writer = new StreamWriter(client, new UTF8Encoding(false)) { AutoFlush = true }) {
                    writer.WriteLine(path ?? "");
                }
            }
            return;
        } catch { }
        foreach (var p in Process.GetProcessesByName(Me).Where(p => p.Id != Process.GetCurrentProcess().Id && p.MainWindowHandle != IntPtr.Zero)) {
            if (IsIconic(p.MainWindowHandle)) ShowWindow(p.MainWindowHandle, 9);
            SetForegroundWindow(p.MainWindowHandle);
            break;
        }
    }

    [STAThread]
    static void Main(string[] args) {
        SetProcessDpiAwarenessContext(new IntPtr(-4));
        Application.EnableVisualStyles();
        var cliPath = ResolveCliPath(args);
        bool createdNew;
        using (var mutex = new Mutex(true, SingleInstanceMutexName, out createdNew)) {
            if (!createdNew) {
                SendToRunningInstance(cliPath);
                return;
            }
            Directory.CreateDirectory(Data);
            Application.Run(new Window(string.IsNullOrEmpty(cliPath) ? null : cliPath));
            GC.KeepAlive(mutex);
        }
    }

    Window(string file) {
        using (var g = Graphics.FromHwnd(IntPtr.Zero)) scale = g.DpiX / 96;
        Text = Me; Icon = Icon.ExtractAssociatedIcon(Application.ExecutablePath); BackColor = Desk; MinimumSize = new Size(S(1000), S(680));
        Place();
        SyncResizePadding();
        wait.Dock = DockStyle.Fill; wait.TextAlign = ContentAlignment.MiddleCenter; wait.Font = new Font("Microsoft YaHei UI", 13); wait.ForeColor = Color.FromArgb(0x47, 0x55, 0x69); wait.Text = "正在打开";
        pick.Text = "回到列表"; pick.Font = new Font("Microsoft YaHei UI", 10); pick.Size = new Size(S(140), S(40)); pick.FlatStyle = FlatStyle.Flat; pick.FlatAppearance.BorderSize = 0;
        pick.BackColor = Color.FromArgb(0x1b, 0x22, 0x26); pick.ForeColor = Color.White; pick.Visible = false; pick.Click += (s, e) => Home();
        web.Dock = DockStyle.Fill; web.DefaultBackgroundColor = Desk; web.Visible = false;
        Controls.Add(pick); Controls.Add(wait); Controls.Add(web);
        Resize += (s, e) => {
            pick.Location = new Point((ClientSize.Width - pick.Width) / 2, ClientSize.Height * 2 / 3);
            SyncResizePadding();
            var isMax = WindowState == FormWindowState.Maximized;
            if (isMax != lastMaximized) {
                lastMaximized = isMax;
                PostWindowState(isMax);
            }
        };
        Shown += async (s, e) => await Begin(file);
        FormClosing += (s, e) => {
            if (busy && MessageBox.Show(this, "正在导出声音，现在关掉这次就白出了。\n\n要关吗？", Me, MessageBoxButtons.YesNo, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2) != DialogResult.Yes) { e.Cancel = true; return; }
            turn++;
            try { pipeCts.Cancel(); } catch { }
            KillActiveProc(true);
            var b = WindowState == FormWindowState.Normal ? Bounds : RestoreBounds;
            File.WriteAllText(PlaceFile, string.Join(" ", b.X, b.Y, b.Width, b.Height, WindowState == FormWindowState.Maximized ? 1 : 0));
        };
    }

    int S(int x) { return (int)(x * scale); }

    void SyncResizePadding() {
        Padding = WindowState == FormWindowState.Maximized
            ? Padding.Empty
            : new Padding(S(3), S(2), S(3), S(3));
    }

    void PostWindowState(bool isMax) {
        try {
            if (web.CoreWebView2 != null) {
                web.CoreWebView2.PostWebMessageAsJson(json.Serialize(new { type = "window-state", maximized = isMax }));
            }
        } catch { }
    }

    void Place() {
        StartPosition = FormStartPosition.Manual;
        try {
            var v = File.ReadAllText(PlaceFile).Split(' ').Select(int.Parse).ToArray(); var b = new Rectangle(v[0], v[1], v[2], v[3]);
            if (Screen.AllScreens.Any(s => s.WorkingArea.IntersectsWith(Rectangle.Inflate(b, -S(100), -S(100))))) {
                Bounds = b;
                if (v[4] == 1) { WindowState = FormWindowState.Maximized; lastMaximized = true; }
                return;
            }
        } catch { }
        var a = Screen.PrimaryScreen.WorkingArea; int w = Math.Min(S(1440), a.Width - S(60)), h = Math.Min(S(940), a.Height - S(40));
        Bounds = new Rectangle(a.X + (a.Width - w) / 2, a.Y + (a.Height - h) / 2, w, h);
    }

    protected override void OnHandleCreated(EventArgs e) {
        base.OnHandleCreated(e);
        int lightMode = 0; DwmSetWindowAttribute(Handle, 20, ref lightMode, 4);
        int roundCorners = 2; DwmSetWindowAttribute(Handle, 33, ref roundCorners, 4);
        var margins = new MARGINS { Left = 0, Right = 0, Top = 0, Bottom = 1 };
        DwmExtendFrameIntoClientArea(Handle, ref margins);
        if (!pipeStarted) {
            pipeStarted = true;
            StartPipeServer();
        }
    }

    void StartPipeServer() {
        Task.Run(async () => {
            var token = pipeCts.Token;
            while (!token.IsCancellationRequested) {
                NamedPipeServerStream server = null;
                bool retryDelay = false;
                try {
                    server = new NamedPipeServerStream(
                        SingleInstancePipeName,
                        PipeDirection.In,
                        NamedPipeServerStream.MaxAllowedServerInstances,
                        PipeTransmissionMode.Byte,
                        PipeOptions.Asynchronous
                    );
                    await server.WaitForConnectionAsync(token).ConfigureAwait(false);
                    using (var reader = new StreamReader(server, Encoding.UTF8, true, 4096, true)) {
                        var line = await reader.ReadLineAsync().ConfigureAwait(false);
                        var msg = line ?? "";
                        Later(() => OnExternalActivate(msg));
                    }
                } catch (OperationCanceledException) {
                    break;
                } catch {
                    retryDelay = true;
                } finally {
                    if (server != null) {
                        try { server.Dispose(); } catch { }
                    }
                }
                if (retryDelay) {
                    try { await Task.Delay(100, token).ConfigureAwait(false); } catch { break; }
                }
            }
        });
    }

    void BringToFrontWindow() {
        if (WindowState == FormWindowState.Minimized || IsIconic(Handle)) {
            ShowWindow(Handle, 9);
        }
        if (!Visible) Show();
        Activate();
        SetForegroundWindow(Handle);
    }

    void OnExternalActivate(string path) {
        BringToFrontWindow();
        if (string.IsNullOrWhiteSpace(path)) return;
        if (!webReady) {
            queuedPath = path;
            return;
        }
        OpenExternalPath(path);
    }

    void OpenExternalPath(string path) {
        string full;
        try { full = Path.GetFullPath(path); }
        catch { return; }
        if (!File.Exists(full)) {
            MessageBox.Show(this, "找不到文件：\n" + full, Me, MessageBoxButtons.OK, MessageBoxIcon.Warning);
            return;
        }
        var current = now ?? opening;
        if (current != null && Same(current, full) && IsProcRunning(activeProc)) return;
        Open(full, KindOf(full));
    }

    protected override void WndProc(ref Message m) {
        if (m.Msg == WM_NCCALCSIZE && m.WParam != IntPtr.Zero) {
            if (IsZoomed(Handle)) {
                var ncc = (NCCALCSIZE_PARAMS)Marshal.PtrToStructure(m.LParam, typeof(NCCALCSIZE_PARAMS));
                int pad = GetSystemMetrics(SM_CXFRAME) + GetSystemMetrics(SM_CXPADDEDBORDER);
                ncc.rgrc0.Left += pad;
                ncc.rgrc0.Top += pad;
                ncc.rgrc0.Right -= pad;
                ncc.rgrc0.Bottom -= pad;
                Marshal.StructureToPtr(ncc, m.LParam, false);
            }
            m.Result = IntPtr.Zero;
            return;
        }

        if (m.Msg == WM_NCHITTEST && WindowState != FormWindowState.Maximized) {
            base.WndProc(ref m);
            if (m.Result == (IntPtr)1) {
                var pt = PointToClient(new Point((short)(m.LParam.ToInt64() & 0xFFFF), (short)((m.LParam.ToInt64() >> 16) & 0xFFFF)));
                int grip = S(6);
                bool left = pt.X <= grip, right = pt.X >= ClientSize.Width - grip;
                bool top = pt.Y <= grip, bottom = pt.Y >= ClientSize.Height - grip;
                if (top && left) { m.Result = (IntPtr)HTTOPLEFT; return; }
                if (top && right) { m.Result = (IntPtr)HTTOPRIGHT; return; }
                if (bottom && left) { m.Result = (IntPtr)HTBOTTOMLEFT; return; }
                if (bottom && right) { m.Result = (IntPtr)HTBOTTOMRIGHT; return; }
                if (top) { m.Result = (IntPtr)HTTOP; return; }
                if (bottom) { m.Result = (IntPtr)HTBOTTOM; return; }
                if (left) { m.Result = (IntPtr)HTLEFT; return; }
                if (right) { m.Result = (IntPtr)HTRIGHT; return; }
            }
            return;
        }

        base.WndProc(ref m);
    }

    async Task Begin(string file) {
        try {
            await web.EnsureCoreWebView2Async(await CoreWebView2Environment.CreateAsync(null, Path.Combine(Data, "页面缓存")));
        } catch (Exception e) { Say("这台电脑缺少显示页面的组件（WebView2）\n\n" + e.Message, false); return; }
        var o = web.CoreWebView2.Settings;
        o.AreDefaultContextMenusEnabled = true;
        o.AreBrowserAcceleratorKeysEnabled = o.IsZoomControlEnabled = o.IsStatusBarEnabled = o.AreDevToolsEnabled = false;
        var editMenuItems = new HashSet<string>(StringComparer.OrdinalIgnoreCase) {
            "undo", "redo", "cut", "copy", "paste", "pasteAndMatchStyle", "delete", "selectAll"
        };
        web.CoreWebView2.ContextMenuRequested += (s, e) => {
            if (!e.ContextMenuTarget.IsEditable && !e.ContextMenuTarget.HasSelection) {
                e.Handled = true;
                return;
            }
            var items = e.MenuItems;
            for (int i = items.Count - 1; i >= 0; i--) {
                var item = items[i];
                if (item.Kind == CoreWebView2ContextMenuItemKind.Separator) continue;
                if (!editMenuItems.Contains(item.Name ?? "")) items.RemoveAt(i);
            }
            for (int i = items.Count - 1; i >= 0; i--) {
                if (items[i].Kind != CoreWebView2ContextMenuItemKind.Separator) continue;
                if (i == 0 || i == items.Count - 1 || items[i - 1].Kind == CoreWebView2ContextMenuItemKind.Separator) {
                    items.RemoveAt(i);
                }
            }
            if (items.Count == 0) e.Handled = true;
        };
        await web.CoreWebView2.AddScriptToExecuteOnDocumentCreatedAsync(FramelessChromeScript);
        web.CoreWebView2.SetVirtualHostNameToFolderMapping("home.example", Path.GetFullPath(Here + @"..\听音\页面"), CoreWebView2HostResourceAccessKind.Allow);
        Directory.CreateDirectory(Covers); web.CoreWebView2.SetVirtualHostNameToFolderMapping("cover.example", Covers, CoreWebView2HostResourceAccessKind.Allow);
        web.CoreWebView2.NewWindowRequested += (s, e) => e.Handled = true;
        web.CoreWebView2.DocumentTitleChanged += (s, e) => { var t = web.CoreWebView2.DocumentTitle; if (!string.IsNullOrEmpty(t)) Text = t.StartsWith(Me) ? t : Me + " · " + t; };
        web.CoreWebView2.NavigationCompleted += (s, e) => {
            if (web.Source.Scheme != "about") {
                web.Visible = true; wait.Visible = pick.Visible = false; web.Focus();
                PostWindowState(WindowState == FormWindowState.Maximized);
            }
        };
        web.CoreWebView2.ProcessFailed += (s, e) => { if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited || e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited) { busy = false; Say("页面出错停了。改动都已经存好，重新打开就行", true); } };
        web.CoreWebView2.WebMessageReceived += (s, e) => {
            var got = json.DeserializeObject(e.WebMessageAsJson); var say = got as string; var ask = got as Dictionary<string, object>;
            if (ask != null) {
                object t;
                if (ask.TryGetValue("type", out t)) {
                    var kind = Convert.ToString(t);
                    if (kind == "window-drag") { BeginInvoke((Action)(() => { ReleaseCapture(); SendMessage(Handle, WM_NCLBUTTONDOWN, (IntPtr)HTCAPTION, IntPtr.Zero); })); return; }
                    if (kind == "window-minimize") { BeginInvoke((Action)(() => WindowState = FormWindowState.Minimized)); return; }
                    if (kind == "window-maximize") { BeginInvoke((Action)(() => WindowState = WindowState == FormWindowState.Maximized ? FormWindowState.Normal : FormWindowState.Maximized)); return; }
                    if (kind == "window-close") { BeginInvoke((Action)Close); return; }
                }
                BeginInvoke((Action)(() => Asked(ask)));
            }
            else if (say == "ready") List();
            else if (say == "home") BeginInvoke((Action)Home);
            else if (say == "open") BeginInvoke((Action)(() => Ask(mode)));
            else if (say == "busy" || say == "idle") busy = say == "busy";
            else if (say == "drop") { var f = e.AdditionalObjects.OfType<CoreWebView2File>().FirstOrDefault(); if (f != null) { var path = f.Path; BeginInvoke((Action)(() => Open(path, KindOf(path)))); } }
        };
        webReady = true;
        var target = queuedPath ?? file;
        queuedPath = null;
        if (!string.IsNullOrWhiteSpace(target) && File.Exists(target)) Open(target, KindOf(target)); else Home();
    }

    static bool IsProcRunning(Process proc) {
        if (proc == null) return false;
        try { return !proc.HasExited; }
        catch { return false; }
    }

    static void KillProcessTree(Process proc) {
        if (proc == null) return;
        int pid;
        try {
            if (proc.HasExited) return;
            pid = proc.Id;
        } catch {
            return;
        }
        try {
            var psi = new ProcessStartInfo("taskkill", "/T /F /PID " + pid) {
                UseShellExecute = false,
                CreateNoWindow = true,
                WindowStyle = ProcessWindowStyle.Hidden,
                RedirectStandardOutput = true,
                RedirectStandardError = true
            };
            using (var tk = Process.Start(psi)) {
                if (tk != null) {
                    tk.OutputDataReceived += (s, e) => { };
                    tk.ErrorDataReceived += (s, e) => { };
                    tk.BeginOutputReadLine();
                    tk.BeginErrorReadLine();
                    tk.WaitForExit(3000);
                }
            }
        } catch { }
        try {
            if (!proc.HasExited) proc.Kill();
        } catch { }
    }

    void KillActiveProc(bool wait) {
        var old = Interlocked.Exchange(ref activeProc, null);
        if (old == null) return;
        if (wait) {
            KillProcessTree(old);
        } else {
            Task.Run(() => KillProcessTree(old));
        }
    }

    void Home() {
        if (busy) { MessageBox.Show(this, "正在导出声音，等它导出完再回列表", Me); return; }
        turn++; now = null; opening = null; Text = Me;
        try { web.CoreWebView2.Stop(); } catch { }
        web.CoreWebView2.Navigate("https://home.example/" + Uri.EscapeDataString("首页.html"));
        KillActiveProc(false);
    }

    object PackList(string kind) {
        return Recent(kind).Select(x => new { 路径 = x.路径, 时 = x.时, 说 = x.说, 图 = x.图 == null ? null : "https://cover.example/" + x.图, 在 = File.Exists(x.路径) }).ToList();
    }

    void List() {
        web.CoreWebView2.PostWebMessageAsJson(json.Serialize(new { 名 = Me, 当前 = mode, 听音 = PackList("听音"), 编曲 = PackList("编曲") }));
    }

    void Asked(Dictionary<string, object> ask) {
        object v;
        if (ask.TryGetValue("切", out v)) { mode = (string)v == "编曲" ? "编曲" : "听音"; List(); }
        else if (ask.TryGetValue("选", out v)) { mode = (string)v == "编曲" ? "编曲" : "听音"; Ask(mode); }
        else if (ask.TryGetValue("打开", out v)) {
            object k; var kind = ask.TryGetValue("类", out k) ? (string)k : KindOf((string)v);
            Open((string)v, kind);
        }
        else if (ask.TryGetValue("拿掉", out v)) {
            object k; var kind = ask.TryGetValue("类", out k) ? (string)k : mode;
            var all = Recent(kind); all.RemoveAll(x => Same(x.路径, (string)v)); Keep(kind, all); List();
        }
        else if (now != null && ask.TryGetValue("说", out v)) {
            var all = Recent(mode); var x = all.FirstOrDefault(p => Same(p.路径, now)); if (x == null) return;
            x.说 = (string)v;
            if (ask.TryGetValue("认", out v)) { x.认 = (string)v; all.RemoveAll(p => p != x && p.认 == x.认); }
            if (ask.TryGetValue("图", out v)) {
                var s = (string)v; string id; using (var h = MD5.Create()) id = BitConverter.ToString(h.ComputeHash(Encoding.UTF8.GetBytes(now.ToLowerInvariant()))).Replace("-", "").Substring(0, 12);
                var data = Convert.FromBase64String(s.Substring(s.IndexOf(',') + 1)); foreach (var old in Directory.GetFiles(Covers, id + "-*")) File.Delete(old);
                x.图 = id + "-" + data.Length + ".png"; File.WriteAllBytes(Path.Combine(Covers, x.图), data);
            }
            Keep(mode, all);
        }
    }

    void Say(string text, bool canPick) { wait.Text = text; wait.Visible = true; wait.BringToFront(); pick.Visible = canPick; pick.BringToFront(); web.Visible = false; }

    void Ask(string kind) {
        var arr = kind == "编曲";
        using (var d = new OpenFileDialog()) {
            d.Title = arr ? "选一个 编曲.json" : "选一首歌";
            d.Filter = arr ? "编曲谱|*.json" : "歌|*.mp3;*.aac;*.m4a;*.wav;*.flac;*.ogg;*.opus;*.mp4;*.mkv|全部|*.*";
            var last = Recent(kind).FirstOrDefault(); if (last != null && Directory.Exists(Path.GetDirectoryName(last.路径))) d.InitialDirectory = Path.GetDirectoryName(last.路径);
            if (d.ShowDialog(this) == DialogResult.OK) Open(d.FileName, kind);
        }
    }

    void Open(string file, string kind) {
        if (busy) { MessageBox.Show(this, "正在导出声音，等它导出完再打开别的", Me); return; }
        KillActiveProc(false);
        file = Path.GetFullPath(file); mode = kind == "编曲" ? "编曲" : "听音"; var arr = mode == "编曲";
        now = null; opening = file;
        int mine = ++turn; var said = new StringBuilder(); bool got = false;
        Say("正在打开\n" + (arr ? Path.GetFileName(Path.GetDirectoryName(file)) : Path.GetFileNameWithoutExtension(file)), false);
        try { web.CoreWebView2.Stop(); } catch { }
        web.CoreWebView2.Navigate("about:blank");
        var envDir = Environment.GetEnvironmentVariable("JSONSOUND_ENV_DIR");
        var envRoot = string.IsNullOrWhiteSpace(envDir) ? Path.GetFullPath(Here + @"..\环境") : Path.GetFullPath(envDir);
        var py = Path.Combine(envRoot, arr ? @"配乐\.venv\Scripts\python.exe" : @"听音\.venv\Scripts\python.exe");
        if (!File.Exists(py)) {                                    // 新电脑：说清缺哪一套、怎么办，不弹系统的"找不到文件"
            opening = null;
            Say(arr ? "这台电脑还没装编曲的环境\n\n在 JsonSound 文件夹里运行一次：python 装.py\n装好后重新打开就行"
                    : "这台电脑没装听音的环境，打不开歌\n\n听音要另一套 Python 和模型，“python 装.py”只装编曲，不含它\n编曲.json 照常能打开\n\n缺：" + py, true);
            return;
        }
        var p = new Process { EnableRaisingEvents = true };
        activeProc = p;
        p.StartInfo = new ProcessStartInfo(
            py,
            "\"" + Path.GetFullPath(Here + (arr ? @"..\编曲\界面.py" : @"..\听音\界面.py")) + "\" \"" + file + "\""
        ) {
            UseShellExecute = false, CreateNoWindow = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8, WorkingDirectory = Path.GetDirectoryName(file)
        };
        p.StartInfo.EnvironmentVariables["PYTHONUTF8"] = "1"; p.StartInfo.EnvironmentVariables["PYTHONUNBUFFERED"] = "1";
        DataReceivedEventHandler line = (s, e) => {
            if (e.Data == null) return;
            lock (said) said.AppendLine(e.Data);
            if (!got && e.Data.StartsWith("http://127.0.0.1:")) {
                got = true;
                Later(() => {
                    if (mine != turn) return;
                    var all = Recent(mode); Touch(all, file); Keep(mode, all); opening = null; now = file;
                    web.CoreWebView2.Navigate(new Uri(e.Data.Trim()).AbsoluteUri);
                });
            }
        };
        p.OutputDataReceived += line; p.ErrorDataReceived += line;
        p.Exited += (s, e) => {
            try { p.WaitForExit(); } catch { }
            string all; lock (said) all = said.ToString().Trim();
            Interlocked.CompareExchange(ref activeProc, null, p);
            try { p.Dispose(); } catch { }
            Later(() => {
                if (mine != turn) return;
                opening = null; now = null;
                if (got) { busy = false; Say("后台停了。改动都已经存好，重新打开就行", true); }
                else Say("打不开\n\n" + (all.Length > 500 ? all.Substring(all.Length - 500) : all), true);
            });
        };
        try { p.Start(); p.BeginOutputReadLine(); p.BeginErrorReadLine(); }
        catch (Exception e) {
            Interlocked.CompareExchange(ref activeProc, null, p);
            opening = null;
            try { p.Dispose(); } catch { }
            Say("打不开\n\n" + e.Message, true);
        }
    }

    void Later(Action f) { try { if (!IsDisposed) BeginInvoke(f); } catch (InvalidOperationException) { } }
}
