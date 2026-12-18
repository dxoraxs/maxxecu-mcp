using System;
using System.Collections.Generic;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Text;
using System.Text.RegularExpressions;

partial class ReadMTune {
    [DllImport("user32.dll")] static extern IntPtr GetParent(IntPtr w);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr w);
    [DllImport("user32.dll")] static extern int GetWindowLong(IntPtr w, int index);
    [DllImport("user32.dll", CharSet=CharSet.Unicode)]
    static extern int GetClassName(IntPtr w, StringBuilder name, int size);
    struct Rect { public int left, top, right, bottom; }
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr w, out Rect rect);
    [DllImport("user32.dll", EntryPoint="SendMessageTimeoutW", CharSet=CharSet.Unicode)]
    static extern IntPtr SetText(IntPtr w, uint msg, IntPtr key, string text, uint flags, uint timeout, out IntPtr result);

    class Control {
        public IntPtr handle, parent;
        public string text;
        public Rect box;
        public bool label;
    }

    static bool Number(string s) {
        return s.Length <= 40 && Regex.IsMatch(s, @"\A-?[0-9]+(?:\.[0-9]+)?\z");
    }

    static bool Caption(string s) {
        return s.Length > 0 && s.Length <= 120 && Regex.IsMatch(s, @"\A[ -~°]+\z");
    }

    // Only match a named group with exactly one label and one numeric edit on a row.
    public static void Fields(string[] args) {
        var main = MainWindow();
        string title = GetText(main);
        uint pid;
        GetWindowThreadProcessId(main, out pid);
        if (IsIconic(main) || !Regex.IsMatch(title, @"\AMaxxECU MTune [0-9.]+ (CONNECTED|DISCONNECTED|OFFLINE)\z"))
            throw new Exception("Check MTune window and connection status");
        var controls = new List<Control>();
        EnumChildWindows(main, delegate(IntPtr w, IntPtr unused) {
            if (!IsWindowVisible(w)) return true;
            var name = new StringBuilder(256);
            GetClassName(w, name, 256);
            bool label = name.ToString().Contains(".STATIC.");
            if (!label && !name.ToString().Contains(".EDIT.")) return true;
            var c = new Control {handle=w, parent=GetParent(w), text=GetText(w), label=label};
            if (GetWindowRect(w, out c.box)) controls.Add(c);
            return true;
        }, IntPtr.Zero);
        var pages = controls.Where(c => c.label && c.parent == main && Caption(c.text)).ToList();
        if (pages.Count != 1) throw new Exception("Ambiguous MTune page");
        string page = pages[0].text;
        foreach (var edit in controls.Where(c => !c.label && Number(c.text))) {
            var group = GetText(edit.parent);
            if (!Caption(group) || !IsWindowEnabled(edit.parent) || !IsWindowEnabled(edit.handle)
                || (GetWindowLong(edit.handle, -16) & 0x824) != 0) continue; // read-only, multiline or password
            var row = controls.Where(c => c.parent == edit.parent && Math.Abs(c.box.top-edit.box.top) <= 5).ToList();
            var labels = row.Where(c => c.label && c.box.left < edit.box.left && c.text != "?" && Caption(c.text)).ToList();
            if (row.Count(c => !c.label) != 1 || labels.Count != 1) continue;
            var units = row.Where(c => c.label && c.box.left >= edit.box.right && Caption(c.text)).ToList();
            if (units.Count > 1) continue;
            string info = String.Join("\t", title, page, group, labels[0].text,
                                      units.Count == 1 ? units[0].text : "", edit.text);
            string identity = String.Join("|", pid, main, pages[0].handle, edit.parent, labels[0].handle, edit.handle, info);
            string id;
            using (var sha = SHA256.Create())
                id = BitConverter.ToString(sha.ComputeHash(Encoding.UTF8.GetBytes(identity))).Replace("-", "");
            if (args.Length == 0) {
                Console.WriteLine(id + "\t" + info);
                continue;
            }
            if (args.Length != 2 || args[0] != id || !Number(args[1])) continue;
            if (MainWindow() != main || GetText(main) != title || GetText(pages[0].handle) != page ||
                GetParent(edit.handle) != edit.parent || GetText(edit.parent) != group ||
                !IsWindowVisible(edit.handle) || !IsWindowEnabled(edit.handle) || GetText(edit.handle) != edit.text)
                break;
            IntPtr result;
            const uint WM_SETTEXT = 12;
            if (SetText(edit.handle, WM_SETTEXT, IntPtr.Zero, args[1], 2, 1000, out result) == IntPtr.Zero ||
                result == IntPtr.Zero || GetText(edit.handle) != args[1])
                throw new Exception("Input unverified. Inspect MTune before doing anything else.");
            Console.WriteLine(args[1]);
            return;
        }
        if (args.Length != 0) throw new Exception("Field changed or unavailable");
    }
}

class MTuneFields {
    static int Main(string[] args) {
        Console.OutputEncoding = new UTF8Encoding(false);
        try {
            ReadMTune.Fields(args);
            return 0;
        } catch (Exception e) {
            Console.Error.WriteLine(e.Message);
            return 1;
        }
    }
}
