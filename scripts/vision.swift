import Foundation
import Vision
// usage: vision <folder with .jpg frames>
// One JSON line per frame: {"f": name, "c": [text boxes], "t": [texts], "r": [face boxes]}
// Boxes are [x0, y0, x1, y1] as fractions of the frame, y from the top.
let dir = URL(fileURLWithPath: CommandLine.arguments[1])
let files = try FileManager.default.contentsOfDirectory(atPath: dir.path).filter { $0.hasSuffix(".jpg") }.sorted()
for f in files {
  let text = VNRecognizeTextRequest()
  text.recognitionLevel = .accurate
  text.recognitionLanguages = ["en-US", "pt-BR"]
  let face = VNDetectFaceRectanglesRequest()
  let h = VNImageRequestHandler(url: dir.appendingPathComponent(f), options: [:])
  try? h.perform([text, face])
  var boxes: [[Double]] = []
  var texts: [String] = []
  for o in text.results ?? [] {
    guard let s = o.topCandidates(1).first?.string.trimmingCharacters(in: .whitespaces), s.count >= 2 else { continue }
    let b = o.boundingBox
    boxes.append([b.minX, 1 - b.maxY, b.maxX, 1 - b.minY])
    texts.append(s)
  }
  var faces: [[Double]] = []
  for o in face.results ?? [] {
    let b = o.boundingBox
    faces.append([b.minX, 1 - b.maxY, b.maxX, 1 - b.minY])
  }
  let data = try JSONSerialization.data(withJSONObject: ["f": f, "c": boxes, "t": texts, "r": faces])
  print(String(data: data, encoding: .utf8)!)
}
