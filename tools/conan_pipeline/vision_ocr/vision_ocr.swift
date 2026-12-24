import Foundation
import Vision
import AppKit

struct OcrBox: Codable {
    let text: String
    let confidence: Float
    // normalized bottom-left origin in Vision, we convert to top-left [x, y, w, h]
    let x: Double
    let y: Double
    let w: Double
    let h: Double
}

struct OcrResult: Codable {
    let path: String
    let boxes: [OcrBox]
    let elapsed_ms: Double
    let error: String?
}

func recognizeImage(at path: String, languages: [String], level: VNRequestTextRecognitionLevel, usesLanguageCorrection: Bool, minTextHeight: Float) -> OcrResult {
    let t0 = CFAbsoluteTimeGetCurrent()
    guard let image = NSImage(contentsOfFile: path),
          let cgImage = image.cgImage(forProposedRect: nil, context: nil, hints: nil) else {
        return OcrResult(path: path, boxes: [], elapsed_ms: (CFAbsoluteTimeGetCurrent() - t0) * 1000.0, error: "failed_to_load_image")
    }

    var boxes: [OcrBox] = []
    var errMsg: String? = nil

    let request = VNRecognizeTextRequest { req, err in
        if let err = err {
            errMsg = err.localizedDescription
            return
        }
        guard let obs = req.results as? [VNRecognizedTextObservation] else { return }
        for o in obs {
            guard let top = o.topCandidates(1).first else { continue }
            let bb = o.boundingBox
            // Vision bbox origin is bottom-left; convert to top-left
            let yTop = 1.0 - bb.origin.y - bb.size.height
            boxes.append(OcrBox(
                text: top.string,
                confidence: top.confidence,
                x: Double(bb.origin.x),
                y: Double(yTop),
                w: Double(bb.size.width),
                h: Double(bb.size.height)
            ))
        }
    }
    request.recognitionLevel = level
    request.recognitionLanguages = languages
    request.usesLanguageCorrection = usesLanguageCorrection
    if minTextHeight > 0 {
        request.minimumTextHeight = minTextHeight
    }

    let handler = VNImageRequestHandler(cgImage: cgImage, options: [:])
    do {
        try handler.perform([request])
    } catch {
        errMsg = error.localizedDescription
    }

    // Sort boxes top-to-bottom, left-to-right
    boxes.sort { a, b in
        if abs(a.y - b.y) > 0.08 {
            return a.y < b.y
        }
        return a.x < b.x
    }

    let dt = (CFAbsoluteTimeGetCurrent() - t0) * 1000.0
    return OcrResult(path: path, boxes: boxes, elapsed_ms: dt, error: errMsg)
}

// CLI args:
// --langs zh-Hans,zh-Hant,en-US
// --fast (default accurate)
// --no-lang-corr (default true)
// --min-height 0.0
// --stdin (read image paths line by line from stdin; otherwise positional args)
var langs = ["zh-Hans", "zh-Hant", "en-US"]
var level: VNRequestTextRecognitionLevel = .accurate
var usesLangCorr = true
var minHeight: Float = 0.0
var readStdin = false
var paths: [String] = []

var i = 1
let args = CommandLine.arguments
while i < args.count {
    let a = args[i]
    if a == "--langs", i + 1 < args.count {
        langs = args[i + 1].split(separator: ",").map { String($0) }
        i += 2
    } else if a == "--fast" {
        level = .fast
        i += 1
    } else if a == "--no-lang-corr" {
        usesLangCorr = false
        i += 1
    } else if a == "--min-height", i + 1 < args.count {
        minHeight = Float(args[i + 1]) ?? 0.0
        i += 2
    } else if a == "--stdin" {
        readStdin = true
        i += 1
    } else {
        paths.append(a)
        i += 1
    }
}

let encoder = JSONEncoder()

func processPath(_ p: String) {
    let trimmed = p.trimmingCharacters(in: .whitespacesAndNewlines)
    if trimmed.isEmpty { return }
    let res = recognizeImage(at: trimmed, languages: langs, level: level, usesLanguageCorrection: usesLangCorr, minTextHeight: minHeight)
    if let data = try? encoder.encode(res), let s = String(data: data, encoding: .utf8) {
        print(s)
        fflush(stdout)
    }
}

if readStdin {
    while let line = readLine() {
        processPath(line)
    }
} else {
    for p in paths {
        processPath(p)
    }
}
