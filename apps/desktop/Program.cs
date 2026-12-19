using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Reflection;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Windows.Forms;
using Microsoft.Web.WebView2.Core;

[assembly: AssemblyTitle("Flagship Financial Engineering System")]
[assembly: AssemblyProduct("Flagship Financial Engineering System")]
[assembly: AssemblyVersion("0.1.0.0")]

internal sealed class Program : ApplicationContext
{
    private readonly Service service = new Service();
    private readonly Dictionary<bool,DesktopWindow> windows = new Dictionary<bool,DesktopWindow>();
    private readonly TaskCompletionSource<CoreWebView2Environment> environment = new TaskCompletionSource<CoreWebView2Environment>();
    private readonly Stopwatch clock = Stopwatch.StartNew();
    private readonly string verification;
    private readonly Activation activation;
    private bool closing;
    private bool failed;
    private int firstPaint;
    private string version;
    private string stage = "startup";

    private Program(Activation owner, string folder, bool monument)
    {
        activation = owner;
        verification = folder;
        EventHandler first = null;
        first = (s,e) => {
            Application.Idle -= first;
            Start(monument);
        };
        Application.Idle += first;
    }

    private void Report(string result)
    {
        if (verification == null) return;
        File.WriteAllText(Path.Combine(verification,"result.json"),Service.Json.Serialize(new {
            mode = "synthetic", execution = "disabled", build = Build.Web, runtime = version,
            result, stage, firstPaintMs = firstPaint, elapsedMs = clock.ElapsedMilliseconds,
            profile = service.ProfilePath == null ? null : Path.GetFileName(service.ProfilePath),
            enginePid = service.EnginePid, peakBytes = Process.GetCurrentProcess().PeakWorkingSet64
        }));
    }

    private void Problem()
    {
        if (closing || failed) return;
        failed = true;
        Environment.ExitCode = 1;
        foreach (var window in windows.Values)
            window.Fail("Preview unavailable during " + stage + ".\nClose the preview, check the local build and WebView2 runtime, then retry.");
        if (verification != null) Shutdown();
    }

    private async void Start(bool monument)
    {
        try
        {
            var initial = Add(monument);
            var ui = System.Threading.SynchronizationContext.Current;
            service.Lost += () => ui.Post(_ => Problem(), null);
            Listen();
            stage = "local service startup";
            await service.Start();
            if (closing) return;
            stage = "WebView2 initialization";
            var options = new CoreWebView2EnvironmentOptions {
                ExclusiveUserDataFolderAccess = true, AreBrowserExtensionsEnabled = false,
                AllowSingleSignOnUsingOSPrimaryAccount = false
            };
            var env = await Service.Within(CoreWebView2Environment.CreateAsync(null,
                Path.Combine(service.ProfilePath, "WebView2"),options),30000);
            if (closing) return;
            environment.SetResult(env);
            stage = "first render";
            await initial.Render(env);
            firstPaint = checked((int)clock.ElapsedMilliseconds);
            version = initial.Runtime;
            stage = "local service";
            if (verification == null) return;
            stage = "Monument verification";
            await initial.Verify(verification);
            stage = "FES verification";
            var other = Add(!monument);
            await other.Render(env);
            await other.Verify(verification);
            if (windows.Count != 2 || !initial.IsReady || !other.IsReady) throw new InvalidDataException();
            stage = "shutdown";
            Shutdown();
        }
        catch (Exception)
        {
            if (windows.Count == 0)
            {
                if (verification == null) MessageBox.Show("Cannot open this preview. Check the built site and local dependencies.");
                failed = true;
                Shutdown();
            }
            else Problem();
        }
    }

    private async void Listen()
    {
        try { await activation.Serve(Activate); }
        catch (Exception) { Problem(); }
    }

    private DesktopWindow Add(bool monument)
    {
        var form = new DesktopWindow(service,monument,verification != null,Activate);
        windows.Add(monument,form);
        form.FormClosing += (s,e) => {
            if (closing) return;
            if (windows.Count == 1)
            {
                e.Cancel = true;
                if (verification == null && !failed && e.CloseReason == CloseReason.UserClosing &&
                    MessageBox.Show(form,"Stop the isolated synthetic preview and close FES?",
                    "Close preview",MessageBoxButtons.OKCancel,MessageBoxIcon.Question) != DialogResult.OK) return;
                form.BeginInvoke(new Action(Shutdown));
            }
        };
        form.FormClosed += (s,e) => windows.Remove(monument);
        form.Show();
        return form;
    }

    private async void Activate(bool monument)
    {
        if (closing || failed) return;
        try
        {
            if (windows.TryGetValue(monument,out var form))
            {
                if (form.WindowState == FormWindowState.Minimized) form.WindowState = FormWindowState.Normal;
                form.Activate();
                return;
            }
            form = Add(monument);
            var env = await environment.Task;
            if (!form.IsDisposed && !closing) await form.Render(env);
        }
        catch (Exception) { if (windows.ContainsKey(monument)) Problem(); }
    }

    private async void Shutdown()
    {
        if (closing) return;
        closing = true;
        foreach (var window in windows.Values.ToArray()) window.Close();
        bool stopped = await service.Stop();
        if (failed || !stopped) Environment.ExitCode = 1;
        Report(failed ? "failed" : stopped ? "verified" : "shutdown unconfirmed");
        ExitThread();
    }

    [STAThread]
    private static int Main(string[] args)
    {
        bool check = args.Length == 1 && Regex.IsMatch(args[0],@"\A--verify=[a-f0-9]{32}\z");
        bool monument = check || (args.Length == 1 && args[0] == "--monument");
        if (!monument && args.Length != 0 && !(args.Length == 1 && args[0] == "--fes")) return 2;
        try
        {
            Application.EnableVisualStyles();
            Application.SetCompatibleTextRenderingDefault(false);
            foreach (string key in Environment.GetEnvironmentVariables().Keys)
                if (key.StartsWith("WEBVIEW2_",StringComparison.OrdinalIgnoreCase))
                    throw new InvalidOperationException("Unexpected WebView2 environment override.");
            string profile = check ? args[0].Substring(9) : "checkout-preview";
            string output = check ? Path.Combine(Build.Root,"outputs","verification","desktop-run-" + profile) : null;
            using (var activation = new Activation(profile))
            {
                if (!activation.Owns) return !check && activation.Notify(monument) ? 0 : 3;
                if (check)
                {
                    if (Directory.Exists(output)) return 4;
                    Directory.CreateDirectory(output);
                }
                using (var app = new Program(activation,output,monument)) Application.Run(app);
            }
            return Environment.ExitCode;
        }
        catch (Exception)
        {
            if (!check) MessageBox.Show("Unable to verify the local preview owner. Check this checkout and close incompatible previews.",
                "Flagship Financial Engineering System",MessageBoxButtons.OK,MessageBoxIcon.Error);
            return 1;
        }
    }
}
