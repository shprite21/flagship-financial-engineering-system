using System;
using System.Drawing;
using System.Runtime.InteropServices;

// Windows shell System.AppUserModel.ID, explicitly per HWND so the two entries can coexist.
internal static class WindowIdentity
{
    [StructLayout(LayoutKind.Sequential, Pack=4)]
    private struct Key { internal Guid Id; internal uint Number; }

    [StructLayout(LayoutKind.Explicit, Size=24)]
    private struct Value
    {
        [FieldOffset(0)] internal ushort Type;
        [FieldOffset(8)] internal IntPtr Pointer;
    }

    [ComImport, Guid("886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99"), InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
    private interface IPropertyStore
    {
        void GetCount(out uint count);
        void GetAt(uint index, out Key key);
        void GetValue(ref Key key, out Value value);
        void SetValue(ref Key key, ref Value value);
        void Commit();
    }

    [DllImport("shell32.dll", PreserveSig=false)]
    private static extern void SHGetPropertyStoreForWindow(IntPtr handle, ref Guid id,
        [MarshalAs(UnmanagedType.Interface)] out IPropertyStore store);

    [DllImport("user32.dll")]
    private static extern bool DestroyIcon(IntPtr icon);

    internal static void Set(IntPtr handle, string appId)
    {
        var guid = typeof(IPropertyStore).GUID;
        SHGetPropertyStoreForWindow(handle,ref guid,out var store);
        var key = new Key { Id = new Guid("9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3"), Number = 5 };
        var value = new Value();
        try
        {
            if (appId != null)
            {
                value.Type = (ushort)VarEnum.VT_LPWSTR;
                value.Pointer = Marshal.StringToCoTaskMemUni(appId);
            }
            store.SetValue(ref key,ref value);
        }
        finally
        {
            if (value.Pointer != IntPtr.Zero) Marshal.FreeCoTaskMem(value.Pointer);
            Marshal.ReleaseComObject(store);
        }
    }

    internal static Icon Logo(bool monument)
    {
        using (var bitmap = new Bitmap(64,64))
        {
            using (var g = Graphics.FromImage(bitmap))
            {
                g.Clear(Color.Black);
                if (monument)
                {
                    Service.Verify(Build.Logo,Build.LogoHash);
                    using (var original = Image.FromFile(Build.Logo))
                        g.DrawImage(original,new Rectangle(0,0,64,64));
                }
                else
                {
                    using (var font = new Font("Segoe UI",21,FontStyle.Bold,GraphicsUnit.Pixel))
                    using (var center = new StringFormat { Alignment = StringAlignment.Center, LineAlignment = StringAlignment.Center })
                        g.DrawString("FES",font,Brushes.White,new RectangleF(0,0,64,64),center);
                }
            }
            var handle = bitmap.GetHicon();
            try { return (Icon)Icon.FromHandle(handle).Clone(); }
            finally { DestroyIcon(handle); }
        }
    }
}
