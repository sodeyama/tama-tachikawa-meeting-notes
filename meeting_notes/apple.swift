import AVFoundation
import Foundation
import Speech

struct ClipTranscript: Codable {
    let text: String
}

@main
struct AppleASR {
    static func main() async {
        do {
            let arguments = CommandLine.arguments.dropFirst()
            let mayInstall = arguments.first == "--install-assets"
            let paths = arguments.dropFirst(mayInstall ? 1 : 0)
            guard !paths.isEmpty, SpeechTranscriber.isAvailable,
                  let locale = await SpeechTranscriber.supportedLocale(
                      equivalentTo: Locale(identifier: "ja-JP")
                  ) else {
                throw CocoaError(.featureUnsupported)
            }
            if mayInstall, !(await SpeechTranscriber.installedLocales.contains(locale)) {
                let transcriber = SpeechTranscriber(locale: locale, preset: .transcription)
                if let request = try await AssetInventory.assetInstallationRequest(supporting: [transcriber]) {
                    try await request.downloadAndInstall()
                }
            }
            guard await SpeechTranscriber.installedLocales.contains(locale) else {
                throw CocoaError(.featureUnsupported)
            }
            let encoder = JSONEncoder()
            for path in paths {
                let text = try await recognize(URL(fileURLWithPath: path), locale: locale)
                let data = try encoder.encode(ClipTranscript(text: text))
                print(String(decoding: data, as: UTF8.self))
            }
        } catch {
            let message = "Apple日本語文字起こしに失敗しました。対応機と日本語アセットを確認してください。初回は --download-apple-assets を指定できます。\n"
            FileHandle.standardError.write(Data(message.utf8))
            exit(1)
        }
    }

    static func recognize(_ url: URL, locale: Locale) async throws -> String {
        let transcriber = SpeechTranscriber(locale: locale, preset: .transcription)
        let analyzer = SpeechAnalyzer(modules: [transcriber])
        let audio = try AVAudioFile(forReading: url)
        let reader = Task {
            var text = ""
            for try await result in transcriber.results where result.isFinal {
                text += String(result.text.characters)
            }
            return text
        }

        do {
            if let lastSample = try await analyzer.analyzeSequence(from: audio) {
                try await analyzer.finalizeAndFinish(through: lastSample)
            } else {
                await analyzer.cancelAndFinishNow()
            }
            return try await reader.value
        } catch {
            reader.cancel()
            await analyzer.cancelAndFinishNow()
            throw error
        }
    }
}
