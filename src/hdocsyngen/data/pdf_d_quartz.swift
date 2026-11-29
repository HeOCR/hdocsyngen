import CoreGraphics
import CoreText
import Foundation

struct Label: Decodable {
    var text: String
    var x: Double
    var y: Double
    var size: Double
    var rgb: [Int]
    var advances: [Double]
}
struct Page: Decodable {
    var labels: [Label]
    var rules: [[Double]]
}
struct Plan: Decodable {
    var width: Double
    var height: Double
    var pages: [Page]
}

guard CommandLine.arguments.count == 4 else { fatalError("plan, font and output required") }
let args = CommandLine.arguments
let plan = try JSONDecoder().decode(Plan.self, from: Data(contentsOf: URL(fileURLWithPath: args[1])))
guard let provider = CGDataProvider(url: URL(fileURLWithPath: args[2]) as CFURL),
      let face = CGFont(provider) else { fatalError("could not read source font") }
var pageRect = CGRect(x: 0, y: 0, width: plan.width, height: plan.height)
guard let pdf = CGContext(URL(fileURLWithPath: args[3]) as CFURL, mediaBox: &pageRect, nil)
else { fatalError("could not create Quartz PDFContext") }
for page in plan.pages {
    pdf.beginPDFPage(nil)
    pdf.setLineWidth(0.6)
    for rule in page.rules {
        pdf.stroke(CGRect(x: rule[0], y: rule[1], width: rule[2], height: rule[3]))
    }
    for label in page.labels {
        let chars = Array(label.text.utf16)
        var glyphs = [CGGlyph](repeating: 0, count: chars.count)
        let font = CTFontCreateWithGraphicsFont(face, label.size, nil, nil)
        guard chars.count == label.advances.count,
              CTFontGetGlyphsForCharacters(font, chars, &glyphs, chars.count)
        else { fatalError("source glyph absent from the declared font") }
        var positions = [CGPoint]()
        var x = label.x
        for advance in label.advances {
            positions.append(CGPoint(x: x, y: label.y))
            x += advance
        }
        pdf.setFillColor(red: Double(label.rgb[0])/255, green: Double(label.rgb[1])/255,
                         blue: Double(label.rgb[2])/255, alpha: 1)
        CTFontDrawGlyphs(font, glyphs, positions, glyphs.count, pdf)
    }
    pdf.endPDFPage()
}
pdf.closePDF()
