using System;
using System.Linq;
using System.Collections.Generic;
using System.Runtime.InteropServices;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;

partial class ReadMTune {
    [DllImport("user32.dll")] static extern bool PostMessage(IntPtr w, uint msg, IntPtr key, IntPtr lparam);
    static string Kind(IntPtr w) {
        var name = new StringBuilder(256);
        GetClassName(w, name, 256);
        var parts = name.ToString().Split('.');
        return parts.Length > 1 ? parts[1] : parts[0].ToUpperInvariant();
    }
    static List<IntPtr> Visible(IntPtr main) {
        var items = new List<IntPtr>();
        EnumChildWindows(main, delegate(IntPtr w, IntPtr unused) {
            if (IsWindowVisible(w)) items.Add(w);
            return true;
        }, IntPtr.Zero);
        return items;
    }
    static IntPtr Top(string pattern) {
        var matches = new List<IntPtr>();
        EnumWindows(delegate(IntPtr w, IntPtr unused) {
            uint pid;
            GetWindowThreadProcessId(w, out pid);
            if (IsWindowVisible(w) && Regex.IsMatch(GetText(w), pattern) &&
                System.Diagnostics.Process.GetProcessById((int)pid).ProcessName.Equals("MaxxECU",StringComparison.OrdinalIgnoreCase))
                matches.Add(w);
            return true;
        }, IntPtr.Zero);
        return matches.SingleOrDefault();
    }
    static IntPtr Button(IntPtr parent, string label) {
        return Visible(parent).Single(w => Kind(w) == "BUTTON" && GetText(w) == label);
    }
    static void Click(IntPtr parent, string label) {
        var button = Button(parent,label);
        if (!IsWindowEnabled(parent) || !IsWindowEnabled(button) || !PostMessage(button, 0xF5, IntPtr.Zero, IntPtr.Zero))
            throw new Exception("Unavailable: " + label);
    }
    const string Title = @"\AMaxxECU MTune 1\.162\.1 CONNECTED\z";
    const string Dialog = @"\ADownload Logs from MaxxECU\z";
    static void Check(IntPtr main, IntPtr dialog) {
        uint a,b;
        GetWindowThreadProcessId(main,out a);
        GetWindowThreadProcessId(dialog,out b);
        if (a != b || main != Top(Title) || dialog != Top(Dialog) || IsWindowEnabled(main) ||
            !IsWindowEnabled(dialog) || IsIconic(main))
            throw new Exception("Check MTune connection and download dialog");
    }
    static void Save(IntPtr main, IntPtr dialog) {
        IntPtr save = IntPtr.Zero;
        for(int i=0;i<80 && save==IntPtr.Zero;i++) {
            Thread.Sleep(100);
            save = Top(@"\ASave As\z");
        }
        uint a,b;
        GetWindowThreadProcessId(main,out a);
        GetWindowThreadProcessId(save,out b);
        if (save==IntPtr.Zero || a!=b || IsWindowEnabled(dialog) || main!=Top(Title))
            throw new Exception("Expected MTune Save As");
        var controls = Visible(save);
        if (!controls.Any(w => GetText(w)=="MaxxECU Compressed Log-file (*.MaxxECU-Zip-log)"))
            throw new Exception("Unexpected log format");
        var edit = controls.Single(w => Kind(w)=="EDIT");
        string stem = GetText(edit);
        if (!Regex.IsMatch(stem,@"\Alog_[0-9]+_t[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{6}\z"))
            throw new Exception("Unexpected recording name");
        string file = stem + ".MaxxECU-Zip-log";
        string path = @"C:\Program Files (x86)\MaxxECU MTune\" + file;
        IntPtr result;
        if (System.IO.File.Exists(path) ||
            SetText(edit,12,IntPtr.Zero,path,2,1000,out result)==IntPtr.Zero ||
            GetText(edit)!=path || !IsWindowEnabled(save) || IsWindowEnabled(dialog))
            throw new Exception("Cannot verify new archive destination");
        Click(save,"&Save");
        Console.WriteLine(stem.Split('_')[1]);
    }
    public static void Download(string[] args) {
        var main = Top(Title);
        if (main == IntPtr.Zero || IsIconic(main)) throw new Exception("MTune 1.162.1 must be CONNECTED");
        var dialog = Top(Dialog);
        if (dialog != IntPtr.Zero || Top(@"\ADownloading Logs from MaxxECU\z") != IntPtr.Zero)
            throw new Exception("Download window already open");
        if (!Visible(main).Any(w => Kind(w)=="STATIC" && GetText(w)=="ECU Logging settings"))
            throw new Exception("Open ECU Logging settings");
        Click(main,"Download logs...");
        for(int i=0;i<50 && dialog==IntPtr.Zero;i++) {
            Thread.Sleep(100);
            dialog = Top(Dialog);
        }
        if (dialog==IntPtr.Zero) throw new Exception("Download dialog unavailable");
        Thread.Sleep(1500);
        Check(main,dialog);
        const string selected = "Download selected";
        var button = Button(dialog,selected);
        if(IsWindowEnabled(button)) throw new Exception("A selection already exists");
        var grid = Visible(dialog).Single(w => GetParent(w)==dialog && Kind(w)=="Window");
        Rect r;
        if (!GetWindowRect(grid,out r) || r.right-r.left != 631 || r.bottom-r.top != 305 ||
            !IsWindowEnabled(grid)) throw new Exception("Unexpected log grid");
        // First checkbox in the fixed MTune 1.162.1 grid, relative to the grid client.
        IntPtr point = (IntPtr)((28 << 16) | 24);
        PostMessage(grid,0x201,(IntPtr)1,point);
        PostMessage(grid,0x202,IntPtr.Zero,point);
        Thread.Sleep(350);
        if (!IsWindowEnabled(button)) {
            PostMessage(grid,0x100,(IntPtr)32,(IntPtr)0x390001);
            PostMessage(grid,0x101,(IntPtr)32,(IntPtr)unchecked((int)0xc0390001));
        }
        for(int i=0;i<40 && !IsWindowEnabled(button);i++) Thread.Sleep(100);
        Check(main,dialog);
        if(!IsWindowEnabled(button)) throw new Exception("No log selected");
        Click(dialog,selected);
        Save(main,dialog);
    }
}
class MTuneDownload {
    static int Main(string[] args) {
        try { ReadMTune.Download(args); return 0; }
        catch(Exception e) { Console.Error.WriteLine(e.Message); return 1; }
    }
}
