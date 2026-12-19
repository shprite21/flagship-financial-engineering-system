using System;
using System.Drawing;
using System.IO;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;
using Microsoft.Web.WebView2.WinForms;

internal sealed class DesktopWindow : Form
{
    private readonly WebView2 view = new WebView2 {
        Dock = DockStyle.Fill, DefaultBackgroundColor = Color.Black, AllowExternalDrop = false
    };
    private readonly Label status = new Label {
        Dock = DockStyle.Fill, TextAlign = ContentAlignment.MiddleCenter, BackColor = Color.Black,
        ForeColor = Color.FromArgb(237,196,130), Font = new Font("Segoe UI", 13),
    };
    private readonly Service service;
    private readonly Action<bool> activate;
    private readonly bool monument;
    internal bool IsReady { get; private set; }
    internal string Runtime => view.CoreWebView2.Environment.BrowserVersionString;

    internal DesktopWindow(Service owner, bool mode, bool verify, Action<bool> open)
    {
        service = owner;
        monument = mode;
        activate = open;
        Text = (mode ? "Monument" : "Flagship Financial Engineering System") + "   ·   Synthetic preview   ·   Execution disabled";
        Icon = WindowIdentity.Logo(mode);
        HandleCreated += (s,e) => WindowIdentity.Set(Handle,monument ? "Flagship.Monument.Preview" : "Flagship.FES.Preview");
        FormClosed += (s,e) => Icon?.Dispose();
        BackColor = Color.Black;
        Width = 1440;
        Height = 940;
        MinimumSize = new Size(400,480);
        AutoScaleMode = AutoScaleMode.Dpi;
        StartPosition = FormStartPosition.CenterScreen;
        if (verify) { ShowInTaskbar = false; Opacity = 0; }
        Controls.Add(view);
        Controls.Add(status);
        status.BringToFront();
        status.Text = (mode ? "MONUMENT" : "FES") + "\n\nStarting the private engine…";
    }

    protected override void OnFormClosing(FormClosingEventArgs e)
    {
        base.OnFormClosing(e);
        if (!e.Cancel && IsHandleCreated) WindowIdentity.Set(Handle,null);
    }

    private void OpenOther(Uri url)
    {
        if (!service.Entry(url)) return;
        bool target = url.AbsolutePath != "/";
        if (target != monument) BeginInvoke(new Action(() => activate(target)));
    }

    private void Download(object sender, CoreWebView2DownloadStartingEventArgs args)
    {
        // Only the three known local JSON export routes can show the runtime's save UI.
        string path = args.DownloadOperation.Uri;
        bool accepted = Uri.TryCreate(path, UriKind.Absolute, out var url) && service.Local(url)
            && url.Query.Length == 0 && url.Fragment.Length == 0
            && Regex.IsMatch(url.AbsolutePath, @"\A/integrations/engine/api/research/monument/((snapshots|tapes|surfaces|forecasts|attributions|breadth)/[0-9a-f]{64}/export|monitor/export/[0-9a-f]{64}|coverage/as-of/[0-9T:.-]+Z)\z")
            && args.DownloadOperation.MimeType == "application/json"
            && Regex.IsMatch(Path.GetFileName(args.ResultFilePath), @"\Amonument-(reports-|capture-|tape-|surface-|forecast-)?[0-9a-f]{64}\.json\z");
        args.Cancel = !accepted;
    }

    private void Gate(CoreWebView2 core)
    {
        var settings = core.Settings;
        settings.AreDevToolsEnabled = false;
        settings.AreBrowserAcceleratorKeysEnabled = false;
        settings.AreHostObjectsAllowed = false;
        settings.IsWebMessageEnabled = false;
        settings.AreDefaultContextMenusEnabled = false;
        settings.IsPasswordAutosaveEnabled = false;
        settings.IsGeneralAutofillEnabled = false;
        settings.IsStatusBarEnabled = false;
        settings.IsSwipeNavigationEnabled = false;
        core.PermissionRequested += (s,e) => e.State = CoreWebView2PermissionState.Deny;
        core.LaunchingExternalUriScheme += (s,e) => e.Cancel = true;
        core.BasicAuthenticationRequested += (s,e) => e.Cancel = true;
        core.FrameNavigationStarting += (s,e) => e.Cancel = true;
        core.DownloadStarting += Download;
        core.NewWindowRequested += (s,e) => {
            e.Handled = true;
            if (e.IsUserInitiated && Uri.TryCreate(e.Uri,UriKind.Absolute,out var uri)) OpenOther(uri);
        };
        core.NavigationStarting += (s,e) => {
            if (!Uri.TryCreate(e.Uri,UriKind.Absolute,out var url) || !service.Local(url)) { e.Cancel = true; return; }
            if (service.Entry(url))
            {
                if ((url.AbsolutePath != "/") != monument) { e.Cancel = true; OpenOther(url); }
                return;
            }
            // An export may start as a navigation. DownloadStarting checks its full identity.
            e.Cancel = !url.AbsolutePath.StartsWith("/integrations/engine/api/research/monument/",StringComparison.Ordinal);
        };
        core.AddWebResourceRequestedFilter("*", CoreWebView2WebResourceContext.All, CoreWebView2WebResourceRequestSourceKinds.All);
        core.WebResourceRequested += (s,e) => {
            if (Uri.TryCreate(e.Request.Uri, UriKind.Absolute, out var url) && (service.Local(url) ||
                (url.Scheme == "ws" && url.UserInfo.Length == 0 && url.Host == "127.0.0.1" &&
                 url.Port == service.Origin.Port && url.PathAndQuery == "/integrations/engine/api/research/monument/monitor/stream"))) return;
            e.Response = core.Environment.CreateWebResourceResponse(null,403,"Blocked","Cache-Control: no-store");
        };
        core.ProcessFailed += (s,e) => {
            if (e.ProcessFailedKind == CoreWebView2ProcessFailedKind.BrowserProcessExited ||
                e.ProcessFailedKind == CoreWebView2ProcessFailedKind.RenderProcessExited)
                Fail("The window stopped. Close this preview and start again.");
        };
    }

    internal void Fail(string reason)
    {
        IsReady = false;
        if (IsDisposed) return;
        status.Text = reason;
        status.Show();
        status.BringToFront();
        view.Dispose();
    }

    internal async Task Render(CoreWebView2Environment environment)
    {
        status.Text = "Opening the " + (monument ? "Monument" : "FES") + " workspace…";
        await view.EnsureCoreWebView2Async(environment);
        var core = view.CoreWebView2;
        Gate(core);
        core.Navigate(new Uri(service.Origin,monument ? "monument" : "").AbsoluteUri);
        var until = DateTime.UtcNow.AddSeconds(70);
        while (DateTime.UtcNow < until && !IsDisposed)
        {
            await Task.Delay(180);
            if (!Uri.TryCreate(core.Source,UriKind.Absolute,out var url) || !service.Entry(url)) continue;
            string check = monument
                ? "document.querySelector('.mn-status[data-good=true] strong')?.textContent==='Analysis ready' && !!document.querySelector('.mn-logo')"
                : "!!document.querySelector('.fes-monument-link') && !!document.querySelector('.learn-metrics') && " +
                  "getComputedStyle(document.querySelector('.learn-metrics')).display==='grid' && " +
                  "document.querySelectorAll('.plot-panel path.recharts-line-curve').length===3";
            if (await core.ExecuteScriptAsync(check) == "true")
            {
                IsReady = true;
                status.Hide();
                view.Focus();
                return;
            }
        }
        throw new TimeoutException();
    }

    internal async Task Verify(string folder)
    {
        var core = view.CoreWebView2;
        if (!IsReady || core.Settings.AreHostObjectsAllowed || core.Settings.IsWebMessageEnabled ||
            core.Settings.AreDevToolsEnabled || !service.Entry(new Uri(core.Source))) throw new InvalidOperationException();
        if (monument)
        {
            var proof = await core.ExecuteScriptAsync(
                "getComputedStyle(document.querySelector('.mn')).backgroundColor==='rgb(0, 0, 0)' && " +
                "getComputedStyle(document.querySelector('.mn-logo')).backgroundImage.includes('/monument.png') && " +
                "document.querySelector('.mn-status').innerText.includes('42/42 usable') && " +
                "/^[a-f0-9]{64}$/.test(new URL(location.href).searchParams.get('snapshot'))");
            if (proof != "true") throw new InvalidDataException();
        }
        using (var file = File.Open(Path.Combine(folder,monument ? "monument.png" : "fes.png"),FileMode.CreateNew))
            await core.CapturePreviewAsync(CoreWebView2CapturePreviewImageFormat.Png,file);
    }
}
