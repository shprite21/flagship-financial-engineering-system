using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text.RegularExpressions;
using System.Threading.Tasks;
using System.Web.Script.Serialization;

internal sealed class Service
{
    internal static readonly JavaScriptSerializer Json = new JavaScriptSerializer { MaxJsonLength = 8192, RecursionLimit = 6 };
    private Process node;
    private volatile bool closing;
    internal Uri Origin { get; private set; }
    internal string ProfilePath { get; private set; }
    internal int Pid => node.Id;
    internal int EnginePid { get; private set; }
    internal event Action Lost;

    internal static string Hash(byte[] data)
    {
        using (var sha = SHA256.Create()) return BitConverter.ToString(sha.ComputeHash(data)).Replace("-", "");
    }

    internal static void Verify(string file, string expected)
    {
        using (var sha = SHA256.Create())
        using (var input = File.OpenRead(file))
        {
            if (BitConverter.ToString(sha.ComputeHash(input)).Replace("-", "") != expected)
                throw new InvalidDataException("Developer build changed.");
        }
    }

    internal static async Task<T> Within<T>(Task<T> task, int ms)
    {
        if (await Task.WhenAny(task, Task.Delay(ms)) != task) throw new TimeoutException();
        return await task;
    }

    private static void CheckRuntime()
    {
        Verify(Build.Node, Build.NodeHash);
        var file = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "runtime.json");
        var bytes = File.ReadAllBytes(file);
        if (Hash(bytes) != Build.ManifestHash) throw new InvalidDataException();
        var reader = new JavaScriptSerializer { MaxJsonLength = 1048576, RecursionLimit = 2 };
        var inputs = reader.Deserialize<Dictionary<string,string>>(System.Text.Encoding.UTF8.GetString(bytes));
        foreach (var item in inputs) Verify(Path.Combine(Build.Root,item.Key), item.Value);
    }

    internal async Task Start()
    {
        string web = Path.Combine(Build.Root, "apps", "web");
        await Task.Run((Action)CheckRuntime);
        if (closing) throw new OperationCanceledException();
        if (File.ReadAllText(Path.Combine(web, "dist", "server", "BUILD_ID")).Trim() != Build.Web)
            throw new InvalidDataException("Rebuild FES for the new frontend.");

        var config = new ProcessStartInfo(Build.Node, "scripts/desktop-service.mjs") {
            WorkingDirectory = web, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true
        };
        var inherited = new HashSet<string>(new[] {
            "PATH", "PATHEXT", "SYSTEMROOT", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR",
            "USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
            "PROGRAMFILES(X86)", "SYSTEMDRIVE", "HOMEDRIVE", "HOMEPATH", "PROCESSOR_ARCHITECTURE",
            "NUMBER_OF_PROCESSORS", "LANG", "LC_ALL", "TZ"
        }, StringComparer.OrdinalIgnoreCase);
        foreach (string key in config.EnvironmentVariables.Keys.Cast<string>().ToArray())
            if (!inherited.Contains(key)) config.EnvironmentVariables.Remove(key);
        config.EnvironmentVariables["WRANGLER_SEND_METRICS"] = "false";
        config.EnvironmentVariables["CLOUDFLARE_CF_FETCH_ENABLED"] = "false";
        var request = new { protocol = 1, build = Build.Web, nonce = Guid.NewGuid().ToString("N") };
        node = new Process { StartInfo = config, EnableRaisingEvents = true };
        node.Exited += (s, e) => { if (!closing) Lost?.Invoke(); };
        if (!node.Start()) throw new InvalidOperationException();
        node.BeginErrorReadLine();
        await node.StandardInput.WriteLineAsync(Json.Serialize(request));
        await node.StandardInput.FlushAsync();
        var line = await Within(node.StandardOutput.ReadLineAsync(), 95000);
        if (line == null || line.Length > 1024 || node.HasExited) throw new InvalidDataException();
        var value = Json.Deserialize<Dictionary<string,object>>(line);
        int port = (int)value["port"];
        var ports = new[] { port, (int)value["callback"], (int)value["enginePort"] };
        var profile = (string)value["profile"];
        EnginePid = (int)value["enginePid"];
        if ((int)value["protocol"] != 1 || (int)value["pid"] != node.Id || EnginePid <= 0 ||
            (string)value["mode"] != "synthetic" || (string)value["execution"] != "disabled" ||
            (string)value["nonce"] != request.nonce || (string)value["build"] != Build.Web ||
            !Regex.IsMatch(profile, @"\Amonument-preview-[A-Za-z0-9]{6}\z") ||
            ports.Any(p => p < 1 || p > 65535) || ports.Distinct().Count() != 3)
            throw new InvalidDataException();
        ProfilePath = Path.Combine(Build.Root, "outputs", "verification", profile);
        if (!Directory.Exists(ProfilePath) || (File.GetAttributes(ProfilePath) & FileAttributes.ReparsePoint) != 0)
            throw new InvalidDataException();
        Origin = new Uri("http://127.0.0.1:" + port + "/");
    }

    internal async Task<bool> Stop()
    {
        closing = true;
        if (node == null) return true;
        try
        {
            if (!node.HasExited)
            {
                try { node.StandardInput.Close(); } catch (IOException) { }
                if (!await Task.Run(() => node.WaitForExit(15000))) return false;
            }
            return node.ExitCode == 0;
        }
        catch (InvalidOperationException) { return false; }
        finally { node.Dispose(); }
    }

    internal bool Local(Uri url)
    {
        return url != null && url.IsAbsoluteUri && url.UserInfo.Length == 0 &&
            url.Host == "127.0.0.1" && url.Port == Origin.Port && url.Scheme == "http";
    }

    internal bool Entry(Uri url)
    {
        return Local(url) && (url.AbsolutePath == "/" || url.AbsolutePath == "/monument" || url.AbsolutePath == "/monument/");
    }
}
