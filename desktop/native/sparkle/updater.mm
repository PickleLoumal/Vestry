// Sparkle owns all update windows and installation. Node-API only exposes the
// standard controller to Electron's main process; no custom user driver or UI.
#import <AppKit/AppKit.h>
#import <Sparkle/Sparkle.h>
#include <node_api.h>
#include <string>

static napi_threadsafe_function events;
static void Emit(NSDictionary *event) {
    if (!events) return;
    NSData *data = [NSJSONSerialization dataWithJSONObject:event options:0 error:nil];
    auto *json = new std::string((const char *)data.bytes, data.length);
    if (napi_call_threadsafe_function(events, json, napi_tsfn_nonblocking) != napi_ok) delete json;
}
static void Deliver(napi_env env, napi_value callback, void *, void *data) {
    auto *json = static_cast<std::string *>(data);
    if (env && callback) {
        napi_value value, receiver, result;
        napi_create_string_utf8(env, json->data(), json->size(), &value);
        napi_get_undefined(env, &receiver);
        napi_call_function(env, receiver, callback, 1, &value, &result);
    }
    delete json;
}

@interface VestryUpdater : NSObject <SPUUpdaterDelegate>
@property(nonatomic, strong) SPUStandardUpdaterController *controller;
@property(nonatomic, copy) NSString *channel;
@property(nonatomic, copy) NSString *probeFeed;
@property BOOL probe;
@property(copy) void (^probeInstall)(void);
@property BOOL prepared;
- (NSDictionary *)preferences;
@end
static VestryUpdater *bridge;

@implementation VestryUpdater
- (NSDictionary *)preferences {
    return @{ @"autoCheck": @(self.controller.updater.automaticallyChecksForUpdates),
              @"autoDownload": @(self.controller.updater.automaticallyDownloadsUpdates),
              @"channel": self.channel };
}
- (void)observeValueForKeyPath:(NSString *)keyPath ofObject:(id)object change:(NSDictionary *)change context:(void *)context {
    Emit(@{ @"event": @"preferences", @"preferences": [self preferences] });
}
- (NSString *)feedURLStringForUpdater:(SPUUpdater *)updater {
    if (self.probeFeed) return self.probeFeed;
    return [NSString stringWithFormat:@"https://github.com/PickleLoumal/Vestry-Releases/releases/download/channel-%@/appcast.xml", self.channel];
}
- (BOOL)updater:(SPUUpdater *)updater mayPerformUpdateCheck:(SPUUpdateCheck)check error:(NSError **)error {
    self.prepared = NO;
    Emit(@{ @"event": @"state", @"state": @{ @"phase": @"checking" } });
    return YES;
}
- (void)state:(NSString *)phase item:(SUAppcastItem *)item {
    Emit(@{ @"event": @"state", @"state": @{ @"phase": phase, @"version": item.displayVersionString } });
}
- (BOOL)updater:(SPUUpdater *)updater shouldProceedWithUpdate:(SUAppcastItem *)item updateCheck:(SPUUpdateCheck)check error:(NSError **)error {
    // Preserve the existing percentage rollout contract (Sparkle's built-in
    // phased rollout is time-based instead). Sparkle still owns version selection.
    NSString *raw = item.propertiesDictionary[@"vestry:rolloutPercentage"];
    NSInteger percentage = raw ? raw.integerValue : 100;
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    if (![defaults objectForKey:@"VestrySparkleRolloutBucket"]) {
        [defaults setInteger:arc4random_uniform(100) forKey:@"VestrySparkleRolloutBucket"];
    }
    if ([defaults integerForKey:@"VestrySparkleRolloutBucket"] < percentage) return YES;
    if (error) *error = [NSError errorWithDomain:SUSparkleErrorDomain code:SUNoUpdateError
        userInfo:@{NSLocalizedDescriptionKey: @"You’re up to date!"}];
    return NO;
}
- (void)updater:(SPUUpdater *)updater didFindValidUpdate:(SUAppcastItem *)item { [self state:@"available" item:item]; }
- (void)updaterDidNotFindUpdate:(SPUUpdater *)updater error:(NSError *)error {
    Emit(@{ @"event": @"state", @"state": @{ @"phase": @"idle" } });
}
- (void)updater:(SPUUpdater *)updater willDownloadUpdate:(SUAppcastItem *)item withRequest:(NSMutableURLRequest *)request {
    [self state:@"downloading" item:item];
}
- (void)updater:(SPUUpdater *)updater willExtractUpdate:(SUAppcastItem *)item { [self state:@"staging" item:item]; }
- (void)updater:(SPUUpdater *)updater willInstallUpdate:(SUAppcastItem *)item {
    // Diagnostic receipt only. Sparkle, never this receipt, decides readiness.
    Emit(@{ @"event": @"prepared", @"version": item.displayVersionString });
}
- (BOOL)updater:(SPUUpdater *)updater willInstallUpdateOnQuit:(SUAppcastItem *)item immediateInstallationBlock:(void (^)(void))install {
    self.prepared = YES;
    [self state:@"ready" item:item];
    // Only the existing isolated CI drill can bypass clicking the standard UI.
    if (self.probe) { self.probeInstall = install; return YES; }
    return NO;
}
- (void)updater:(SPUUpdater *)updater didFinishUpdateCycleForUpdateCheck:(SPUUpdateCheck)check error:(NSError *)error {
    BOOL sparkle = [error.domain isEqualToString:SUSparkleErrorDomain];
    BOOL completed = !error || (sparkle && error.code == SUNoUpdateError);
    BOOL cancelled = sparkle && (error.code == SUInstallationCanceledError || error.code == SUInstallationAuthorizeLaterError);
    if (completed || cancelled) {
        if (completed) Emit(@{ @"event": @"recovered" });
        if (!self.prepared) Emit(@{ @"event": @"state", @"state": @{ @"phase": @"idle" } });
        return;
    }
    // The completion delegate owns this cycle's result and knows whether the
    // user initiated it. A download/appcast error can wrap the actual URL error.
    NSMutableArray *causes = [NSMutableArray array];
    for (NSError *cause = error; [cause isKindOfClass:NSError.class] && causes.count < 8;
         cause = cause.userInfo[NSUnderlyingErrorKey]) {
        [causes addObject:@{ @"domain": cause.domain, @"code": @(cause.code), @"message": cause.localizedDescription }];
    }
    Emit(@{ @"event": @"error", @"message": error.localizedDescription, @"causes": causes,
            @"check": check == SPUUpdateCheckUpdates ? @"manual" : @"background" });
}
@end

static napi_value Undefined(napi_env env) { napi_value result; napi_get_undefined(env, &result); return result; }
static napi_value JSON(napi_env env, NSDictionary *value) {
    NSData *data = [NSJSONSerialization dataWithJSONObject:value options:0 error:nil];
    napi_value result; napi_create_string_utf8(env, (const char *)data.bytes, data.length, &result); return result;
}
static NSDictionary *ReadOptions(napi_env env, napi_value value) {
    size_t length;
    if (napi_get_value_string_utf8(env, value, nullptr, 0, &length) != napi_ok) return nil;
    std::string json(length + 1, '\0');
    napi_get_value_string_utf8(env, value, json.data(), json.size(), &length);
    id result = [NSJSONSerialization JSONObjectWithData:[NSData dataWithBytes:json.data() length:length] options:0 error:nil];
    return [result isKindOfClass:NSDictionary.class] ? result : nil;
}
static napi_value Start(napi_env env, napi_callback_info info) {
    size_t argc = 2; napi_value args[2]; napi_get_cb_info(env, info, &argc, args, nullptr, nullptr);
    if (bridge) { napi_throw_error(env, nullptr, "Sparkle is already started"); return nullptr; }
    NSDictionary *options = argc == 2 ? ReadOptions(env, args[0]) : nil;
    if (!options || !NSThread.isMainThread) { napi_throw_error(env, nullptr, "Sparkle requires main-process options"); return nullptr; }
    napi_value name; napi_create_string_utf8(env, "Sparkle events", NAPI_AUTO_LENGTH, &name);
    if (napi_create_threadsafe_function(env, args[1], nullptr, name, 0, 1, nullptr, nullptr, nullptr, Deliver, &events) != napi_ok) return nullptr;
    napi_unref_threadsafe_function(env, events);
    bridge = [VestryUpdater new];
    bridge.channel = options[@"channel"];
    bridge.probeFeed = options[@"probeFeed"];
    bridge.probe = bridge.probeFeed != nil;
    bridge.controller = [[SPUStandardUpdaterController alloc] initWithStartingUpdater:NO updaterDelegate:bridge userDriverDelegate:nil];
    SPUUpdater *updater = bridge.controller.updater;
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    if (![defaults boolForKey:@"VestrySparklePreferencesMigrated"]) {
        updater.automaticallyChecksForUpdates = [options[@"autoCheck"] boolValue];
        updater.automaticallyDownloadsUpdates = [options[@"autoDownload"] boolValue];
    }
    NSError *error;
    if (![updater startUpdater:&error]) {
        bridge = nil;
        napi_release_threadsafe_function(events, napi_tsfn_abort); events = nullptr;
        napi_throw_error(env, nullptr, error.localizedDescription.UTF8String); return nullptr;
    }
    [defaults setBool:YES forKey:@"VestrySparklePreferencesMigrated"];
    [updater addObserver:bridge forKeyPath:@"automaticallyChecksForUpdates" options:0 context:nullptr];
    [updater addObserver:bridge forKeyPath:@"automaticallyDownloadsUpdates" options:0 context:nullptr];
    if (bridge.probe) {
        updater.automaticallyChecksForUpdates = YES;
        updater.automaticallyDownloadsUpdates = YES;
        [updater checkForUpdatesInBackground];
    }
    return JSON(env, [bridge preferences]);
}
static napi_value Preferences(napi_env env, napi_callback_info info) { return JSON(env, [bridge preferences]); }
static napi_value Configure(napi_env env, napi_callback_info info) {
    size_t argc = 1; napi_value arg; napi_get_cb_info(env, info, &argc, &arg, nullptr, nullptr);
    NSDictionary *options = argc == 1 ? ReadOptions(env, arg) : nil;
    if (!options) { napi_throw_error(env, nullptr, "Invalid Sparkle preferences"); return nullptr; }
    BOOL changedChannel = ![bridge.channel isEqual:options[@"channel"]];
    if (changedChannel && bridge.controller.updater.sessionInProgress) {
        napi_throw_error(env, nullptr, "Finish or cancel the current update before changing channels"); return nullptr;
    }
    bridge.channel = options[@"channel"];
    SPUUpdater *updater = bridge.controller.updater;
    if (updater.automaticallyChecksForUpdates != [options[@"autoCheck"] boolValue]) updater.automaticallyChecksForUpdates = [options[@"autoCheck"] boolValue];
    if (updater.automaticallyDownloadsUpdates != [options[@"autoDownload"] boolValue]) updater.automaticallyDownloadsUpdates = [options[@"autoDownload"] boolValue];
    if (changedChannel) [updater resetUpdateCycle];
    return Undefined(env);
}
static napi_value Check(napi_env env, napi_callback_info info) {
    if (bridge.controller.updater.canCheckForUpdates) [bridge.controller checkForUpdates:nil];
    else [bridge.controller.userDriver showUpdateInFocus];
    return Undefined(env);
}
static napi_value Install(napi_env env, napi_callback_info info) {
    if (bridge.probeInstall) bridge.probeInstall();
    else return Check(env, info);
    return Undefined(env);
}
static napi_value Dispose(napi_env env, napi_callback_info info) {
    // Keep Sparkle's controller alive until process termination: its installer
    // must observe the normal quit, including updates scheduled to install on quit.
    if (events) { napi_release_threadsafe_function(events, napi_tsfn_abort); events = nullptr; }
    return Undefined(env);
}
static napi_value Init(napi_env env, napi_value exports) {
    napi_property_descriptor methods[] = {
        {"start", nullptr, Start, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"getPreferences", nullptr, Preferences, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"setPreferences", nullptr, Configure, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"checkForUpdates", nullptr, Check, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"install", nullptr, Install, nullptr, nullptr, nullptr, napi_default, nullptr},
        {"dispose", nullptr, Dispose, nullptr, nullptr, nullptr, napi_default, nullptr},
    };
    napi_define_properties(env, exports, sizeof(methods) / sizeof(methods[0]), methods); return exports;
}
NAPI_MODULE(vestry_sparkle, Init)
