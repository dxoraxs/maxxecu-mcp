import CoreGraphics
import Foundation

guard CGPreflightScreenCaptureAccess() else {
    FileHandle.standardError.write(Data("Нет разрешения macOS на запись экрана".utf8))
    exit(1)
}
let windows = CGWindowListCopyWindowInfo(.optionAll, 0) as? [[String: Any]] ?? []
for window in windows {
    guard let owner = window[kCGWindowOwnerName as String] as? String,
          ["wine", "MaxxECU.exe", "Wine MTune"].contains(owner),
          let title = window[kCGWindowName as String] as? String,
          title.hasPrefix("MaxxECU MTune"),
          let id = window[kCGWindowNumber as String] as? Int else { continue }
    print(id)
    exit(0)
}
exit(2)
