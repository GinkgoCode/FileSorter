#import <Cocoa/Cocoa.h>
#import <CoreGraphics/CoreGraphics.h>
#import <mach/machine.h>

// Inspect only geometry and PID. No screenshots or accessibility permissions.
static BOOL hasWindow(pid_t pid) {
    NSArray *windows = CFBridgingRelease(CGWindowListCopyWindowInfo(
        kCGWindowListOptionOnScreenOnly, kCGNullWindowID));
    for (NSDictionary *w in windows) {
        if ([w[(__bridge NSString *)kCGWindowOwnerPID] intValue] != pid ||
            [w[(__bridge NSString *)kCGWindowLayer] intValue] != 0) continue;
        NSDictionary *bounds = w[(__bridge NSString *)kCGWindowBounds];
        if ([bounds[@"Width"] intValue] >= 600 && [bounds[@"Height"] intValue] >= 400)
            return YES;
    }
    return NO;
}

int main(int argc, char **argv) {
    @autoreleasepool {
        if (argc != 2) return 2;
        NSTask *task = [NSTask new];
        task.executableURL = [NSURL fileURLWithPath:@(argv[1])];
        NSError *error = nil;
        if (![task launchAndReturnError:&error]) {
            NSLog(@"Launch failed: %@", error);
            return 1;
        }
        pid_t pid = task.processIdentifier;
        int stable = 0;
        for (int i = 0; i < 90 && task.running; i++) {
            [[NSRunLoop currentRunLoop] runUntilDate:[NSDate dateWithTimeIntervalSinceNow:0.5]];
            NSRunningApplication *app = [NSRunningApplication runningApplicationWithProcessIdentifier:pid];
            if (app.finishedLaunching && [app.bundleIdentifier isEqual:@"io.github.ginkgocode.filesorter"]
                && hasWindow(pid)) {
#if defined(__arm64__)
                if (app.executableArchitecture != CPU_TYPE_ARM64) break;
#else
                if (app.executableArchitecture != CPU_TYPE_X86_64) break;
#endif
                if (++stable == 20 && task.running) {
                    NSLog(@"PASS pid=%d native CPU=%ld, main window visible for 20 samples",
                          pid, (long)app.executableArchitecture);
                    [task terminate];
                    return 0;
                }
            } else stable = 0;
        }
        NSLog(@"FAIL pid=%d running=%d stable=%d", pid, task.running, stable);
        if (task.running) [task terminate];
        return 1;
    }
}
