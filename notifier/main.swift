// prtabs notifier: posts one macOS notification under prtabs's own name and icon,
// and opens the report when it is clicked.
//
//   prtabs.app/Contents/MacOS/prtabs --title T [--subtitle S] [--body B] [--open FILE]
//
// Launched with no arguments (macOS does this when a banner is clicked after the
// app has quit), it only waits for that click and opens the file.

import AppKit
import UserNotifications

let requestID = "prtabs-latest"   // one id, so a new banner replaces the last one

func parse(_ args: [String]) -> [String: String] {
    var out: [String: String] = [:]
    var i = 1
    while i < args.count {
        if args[i].hasPrefix("--"), i + 1 < args.count {
            out[String(args[i].dropFirst(2))] = args[i + 1]
            i += 2
        } else {
            i += 1
        }
    }
    return out
}

func fail(_ message: String, code: Int32) -> Never {
    FileHandle.standardError.write(Data("prtabs notifier: \(message)\n".utf8))
    exit(code)
}

final class Notifier: NSObject, NSApplicationDelegate, UNUserNotificationCenterDelegate {
    let center = UNUserNotificationCenter.current()

    func applicationWillFinishLaunching(_ note: Notification) {
        center.delegate = self   // set early so a click that relaunched us is delivered
    }

    func applicationDidFinishLaunching(_ note: Notification) {
        // Never linger: the first run can sit on the permission prompt indefinitely.
        quit(after: 300)
        let opts = parse(CommandLine.arguments)
        guard let title = opts["title"] else {
            quit(after: 5)
            return
        }
        let open = UNNotificationAction(identifier: "open", title: "Open report", options: [.foreground])
        center.setNotificationCategories([
            UNNotificationCategory(identifier: "prs", actions: [open], intentIdentifiers: [])
        ])
        center.requestAuthorization(options: [.alert, .sound]) { granted, error in
            guard granted else {
                fail("notifications are off for prtabs (System Settings > Notifications)", code: 2)
            }
            let content = UNMutableNotificationContent()
            content.title = title
            content.subtitle = opts["subtitle"] ?? ""
            content.body = opts["body"] ?? ""
            content.sound = .default
            content.categoryIdentifier = "prs"
            content.threadIdentifier = "prtabs"
            if let path = opts["open"] { content.userInfo = ["open": path] }
            let request = UNNotificationRequest(identifier: requestID, content: content, trigger: nil)
            self.center.add(request) { error in
                if let error { fail(error.localizedDescription, code: 1) }
                self.quit(after: 30)
            }
        }
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                didReceive response: UNNotificationResponse,
                                withCompletionHandler done: @escaping () -> Void) {
        if response.actionIdentifier != UNNotificationDismissActionIdentifier,
           let path = response.notification.request.content.userInfo["open"] as? String {
            NSWorkspace.shared.open(URL(fileURLWithPath: path))
        }
        done()
        quit(after: 0.5)
    }

    func userNotificationCenter(_ center: UNUserNotificationCenter,
                                willPresent notification: UNNotification,
                                withCompletionHandler done: @escaping (UNNotificationPresentationOptions) -> Void) {
        done([.banner, .list, .sound])
    }

    func quit(after seconds: Double) {
        DispatchQueue.main.asyncAfter(deadline: .now() + seconds) { NSApp.terminate(nil) }
    }
}

let app = NSApplication.shared
let notifier = Notifier()
app.delegate = notifier
app.setActivationPolicy(.accessory)
app.run()
