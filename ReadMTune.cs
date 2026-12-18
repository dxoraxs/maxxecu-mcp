using System;
using System.Diagnostics;
using System.Runtime.InteropServices;
using System.Text;

partial class ReadMTune {
    [DllImport("user32.dll")] static extern bool IsWindowEnabled(IntPtr window);
    delegate bool Visit(IntPtr window, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumWindows(Visit visit, IntPtr data);
    [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr parent, Visit visit, IntPtr data);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr window);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr window, out uint pid);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern IntPtr SendMessageTimeout(IntPtr window, uint message, IntPtr size,
        StringBuilder text, uint flags, uint timeout, out IntPtr result);

    static string GetText(IntPtr window) {
        var text = new StringBuilder(512);
        IntPtr result;
        const uint WM_GETTEXT = 13;
        SendMessageTimeout(window, WM_GETTEXT, (IntPtr)text.Capacity, text, 2, 150, out result);
        return text.ToString();
    }

    static bool Read(IntPtr window, IntPtr unused) {
        if (IsWindowVisible(window)) {
            var text = GetText(window);
            if (text.Length > 0) Console.WriteLine(text);
        }
        return true;
    }

    static IntPtr Find(IntPtr parent, Visit match) {
        IntPtr found = IntPtr.Zero;
        Visit visit = delegate(IntPtr window, IntPtr unused) {
            if (IsWindowVisible(window) && match(window, unused)) {
                found = window;
                return false;
            }
            return true;
        };
        if (parent == IntPtr.Zero) EnumWindows(visit, parent);
        else EnumChildWindows(parent, visit, IntPtr.Zero);
        if (found == IntPtr.Zero || !IsWindowEnabled(found)) throw new Exception("MTune unavailable or modal dialog open");
        return found;
    }

    static IntPtr MainWindow() {
        return Find(IntPtr.Zero, delegate(IntPtr w, IntPtr unused) {
            uint pid;
            GetWindowThreadProcessId(w,out pid);
            return GetText(w).StartsWith("MaxxECU MTune ") &&
                Process.GetProcessById((int)pid).ProcessName.Equals("MaxxECU",StringComparison.OrdinalIgnoreCase);
        });
    }

    static int Main() {
        Console.OutputEncoding = new UTF8Encoding(false);
        try {
            var main = MainWindow();
            Read(main, IntPtr.Zero);
            EnumChildWindows(main,Read,IntPtr.Zero);
            return 0;
        } catch(Exception e) {
            Console.Error.WriteLine(e.Message);
            return 1;
        }
    }
}
