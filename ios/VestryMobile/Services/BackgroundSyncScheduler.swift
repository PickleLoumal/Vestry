import BackgroundTasks
import Foundation

enum BackgroundSyncScheduler {
    static let identifier = "com.vestry.mobile.sync"

    static func schedule() {
        let request = BGAppRefreshTaskRequest(identifier: identifier)
        request.earliestBeginDate = Date(timeIntervalSinceNow: 15 * 60)
        do {
            try BGTaskScheduler.shared.submit(request)
        } catch {
            #if DEBUG
            print("Unable to schedule Vestry background sync: \(error)")
            #endif
        }
    }
}
