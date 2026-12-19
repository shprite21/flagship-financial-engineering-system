using System;
using System.Diagnostics;
using System.IO;
using System.IO.Pipes;
using System.Runtime.InteropServices;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Threading;
using System.Threading.Tasks;
using Microsoft.Win32.SafeHandles;

// The pipe carries one local activation byte, never a URL, command or broker setting.
internal sealed class Activation : IDisposable
{
    [DllImport("kernel32.dll", SetLastError=true)]
    private static extern bool GetNamedPipeServerProcessId(SafePipeHandle pipe, out uint pid);
    [DllImport("kernel32.dll", SetLastError=true)]
    private static extern bool GetNamedPipeClientProcessId(SafePipeHandle pipe, out uint pid);

    private readonly string name;
    private readonly Mutex mutex;
    private readonly SecurityIdentifier sid;
    private readonly CancellationTokenSource stopped = new CancellationTokenSource();
    internal bool Owns { get; }

    internal Activation(string profile)
    {
        sid = WindowsIdentity.GetCurrent().User;
        name = "FES." + Service.Hash(Encoding.UTF8.GetBytes(sid.Value + "|" + Build.Root.ToUpperInvariant() + "|" + profile));
        var access = new MutexSecurity();
        access.SetAccessRuleProtection(true,false);
        access.AddAccessRule(new MutexAccessRule(sid,MutexRights.FullControl,AccessControlType.Allow));
        mutex = new Mutex(true, @"Local\" + name, out bool created, access);
        Owns = created;
    }

    private static bool SameImage(PipeStream pipe, bool client)
    {
        uint pid;
        if (!(client ? GetNamedPipeServerProcessId(pipe.SafePipeHandle,out pid)
                     : GetNamedPipeClientProcessId(pipe.SafePipeHandle,out pid))) return false;
        try
        {
            using (var remote = Process.GetProcessById(checked((int)pid)))
            using (var current = Process.GetCurrentProcess())
                return remote.SessionId == current.SessionId && string.Equals(current.MainModule.FileName,
                    remote.MainModule.FileName,StringComparison.OrdinalIgnoreCase);
        }
        catch (Exception) { return false; }
    }

    internal bool Notify(bool monument)
    {
        using (var client = new NamedPipeClientStream(".",name,PipeDirection.InOut,PipeOptions.Asynchronous,
                                                     TokenImpersonationLevel.Identification))
        {
            client.Connect(3000);
            if (!SameImage(client,true)) return false;
            client.WriteByte(monument ? (byte)2 : (byte)1);
            var result = new byte[1];
            var read = client.ReadAsync(result,0,1);
            return read.Wait(4000) && read.Result == 1 && result[0] == 1;
        }
    }

    internal async Task Serve(Action<bool> open)
    {
        var acl = new PipeSecurity();
        acl.SetAccessRuleProtection(true,false);
        acl.AddAccessRule(new PipeAccessRule(sid,PipeAccessRights.FullControl,AccessControlType.Allow));
        while (!stopped.IsCancellationRequested)
        {
            using (var pipe = new NamedPipeServerStream(name,PipeDirection.InOut,1,PipeTransmissionMode.Byte,
                    PipeOptions.Asynchronous,64,64,acl))
            try
            {
                await pipe.WaitForConnectionAsync(stopped.Token);
                if (!SameImage(pipe,false)) continue;
                var mode = new byte[1];
                var received = await Service.Within(pipe.ReadAsync(mode,0,1,stopped.Token),2000);
                if (received != 1 || (mode[0] != 1 && mode[0] != 2)) continue;
                open(mode[0] == 2);
                pipe.WriteByte(1);
            }
            catch (OperationCanceledException) when (stopped.IsCancellationRequested) { return; }
            catch (TimeoutException) { }
            catch (IOException) { }
        }
    }

    public void Dispose()
    {
        stopped.Cancel();
        if (Owns) mutex.ReleaseMutex();
        mutex.Dispose();
        stopped.Dispose();
    }
}
