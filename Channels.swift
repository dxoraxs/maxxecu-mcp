import Foundation
import CoreGraphics
import ImageIO

// Keep the original pixels. Vision may merge adjacent values into one number.
let data = FileHandle.standardInput.readDataToEndOfFile()
guard let source = CGImageSourceCreateWithData(data as CFData, nil),
      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { exit(1) }
let height = min(image.height, max(160, image.height / 5))
let rect = CGRect(x: 0, y: image.height - height, width: image.width, height: height)
let output = NSMutableData()
guard let panel = image.cropping(to: rect),
      let dest = CGImageDestinationCreateWithData(output, "public.png" as CFString, 1, nil) else { exit(1) }
CGImageDestinationAddImage(dest, panel, nil)
guard CGImageDestinationFinalize(dest) else { exit(1) }
FileHandle.standardOutput.write(output as Data)
