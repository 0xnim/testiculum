# GO-RETICULUM rnsd Test Failure Analysis Report

**Date:** 2026-05-20  
**Repo:** ~/go-reticulum/  
**Package:** ./cmd/rnsd  
**Go Version:** go1.26.3 darwin/arm64  

---

## Summary

- **Total tests:** 49 (5 unit + 44 integration)
- **PASS:** 26
- **FAIL:** 23
- **Pass rate:** 53%

---

## PASSING TESTS (26)

### Unit Tests (5)
| Test | Status |
|------|--------|
| TestAllSameRune | PASS |
| TestExpandCountFlags | PASS |
| TestToInt | PASS |
| TestToUint64 | PASS |
| TestToFloat | PASS |

### Integration Tests (21)
| Test | Status |
|------|--------|
| TestRNSDIntegration_ExampleConfig | PASS |
| TestRNSDIntegration_Version | PASS |
| TestRNSDIntegration_Help | PASS |
| TestRNSDIntegration_UnknownFlagExit2 | PASS |
| TestRNSDIntegration_UnexpectedPositionalExit2 | PASS |
| TestRNSDIntegration_ServiceCreatesLogfile | PASS |
| TestRNSDIntegration_InteractiveQuit | PASS |
| TestRNSDIntegration_CoreShareInstanceYesAllowsRNStatus | PASS |
| TestRNSDIntegration_CoreShareInstanceNoRejectsRNStatus | PASS |
| TestRNSDIntegration_CoreSharedInstanceTCPAllowsRNStatus | PASS |
| TestRNSDIntegration_CoreDifferentInstanceNamesDoNotConflict | PASS |
| TestRNSDIntegration_CoreEnableTransportDisabledHidesTransportIDs | PASS |
| TestRNSDIntegration_CoreInvalidRemoteManagementACLExits1 | PASS |
| TestRNSDIntegration_CoreInvalidMTUIgnoredAndStillStarts | PASS |
| TestRNSDIntegration_ValidationInvalidRPCKeyFallsBackWithLog | PASS |
| TestRNSDIntegration_ValidationInvalidSharedInstanceTypeFallsBackToDefault | PASS |
| TestRNSDIntegration_ValidationInvalidSharedInstancePortsFallbackToDefaults | PASS |
| TestRNSDIntegration_Persistence_SharedInstanceUnixReusesInstanceNameAfterRestart | PASS |
| TestRNSDIntegration_Persistence_SharedInstanceTCPReusesPortsAfterRestart | PASS |

---

## FAILING TESTS (23) — Categorized

### Category 1: Shared Instance Authentication Failure — "digest sent was rejected" (6 tests)

**Error:** `[Error] Could not contact shared instance for interface stats: digest sent was rejected`  
**JSON returned:** `{}` (empty, no `interfaces` key)

**Failing tests:**
1. `TestRNSDIntegration_CoreRPCKeyMismatchRejectsClient` (line 522)
2. `TestRNSDIntegration_CoreNetworkIdentityCreatedAndReported` (line 558)
3. `TestRNSDIntegration_CoreRemoteManagementAllowedIdentityCanQuerySelf` (line 691)
4. `TestRNSDIntegration_CoreRemoteManagementDeniedIdentityFails` (line 753)
5. `TestRNSDIntegration_Persistence_NetworkIdentitySurvivesRestart` (line 1607)

**Root cause (source code):**  
In `~/go-reticulum/rns/reticulum.go`:
- **Server-side** (line 2353–2362): The RPC server verifies the client's HMAC-MD5 digest against `r.RPCKey`. If the HMAC doesn't match, it returns `"digest sent was rejected"`.
- **Client-side** (line 2999–3001): The client receives `#FAILURE#` from the server instead of `#WELCOME#`, returning the same error.
- **RPC Key derivation** (lines 604–629): The RPC key defaults to `FullHash(TransportIdentity.GetPrivateKey())`, then falls back to loading from storage, then falls back to `FullHash("reticulum")`.
- **RPC listener** (line 634): Only starts for `r.IsSharedInstance == true` (the instance that successfully started the local server).

**Test failure mechanism:**
The test creates a fresh config directory with `share_instance = Yes`. The new rnsd instance connects to the **pre-existing system-wide shared instance** (PID 85452: `~/go-reticulum/rnsd`, started from the user's `~/.reticulum/`). The existing instance has its own RPC key derived from its transport identity. The test instance cannot authenticate because it doesn't share the same transport identity/RPC key.

---

### Category 2: rnstatus Returns Empty JSON — "interfaces missing or wrong type: <nil>" (17 tests)

**Error:** `interfaces missing or wrong type: <nil>` at `findInterfaceByShortNameRNSD()`  
**Fatal line:** `rnsd_integration_test.go:181` — `t.Fatalf("interfaces missing or wrong type: %T", stats["interfaces"])`

**Failing tests:**
1. `TestRNSDIntegration_InterfaceCommonEnabledGatingVisibleInStatus`
2. `TestRNSDIntegration_InterfaceCommonModeBitrateIFACAndNetnameVisibleInStatus`
3. `TestRNSDIntegration_InterfaceCommonAnnounceSettingsAcceptedAtStartup`
4. `TestRNSDIntegration_InterfaceCommonAliasKeysAcceptedAtStartup`
5. `TestRNSDIntegration_InterfaceDriverUDPVisibleInStatus`
6. `TestRNSDIntegration_InterfaceDriverTCPServerVisibleInStatus`
7. `TestRNSDIntegration_InterfaceDriverTCPClientVisibleInStatus`
8. `TestRNSDIntegration_InterfaceDriverPipeVisibleInStatus`
9. `TestRNSDIntegration_InterfaceDriverAutoVisibleInStatus`
10. `TestRNSDIntegration_InterfaceDriverWeaveVisibleInStatus`
11. `TestRNSDIntegration_ValidationInvalidModeFallsBackToFull`
12. `TestRNSDIntegration_ValidationInvalidBitrateFallsBackToDefault`
13. `TestRNSDIntegration_ValidationInvalidAnnounceSettingsIgnored`
14. `TestRNSDIntegration_Persistence_UDPInterfaceConfigSurvivesRestart`
15. `TestRNSDIntegration_Persistence_PipeInterfaceSurvivesRestart`
16. `TestRNSDIntegration_Persistence_TCPServerInterfaceSurvivesRestart`
17. `TestRNSDIntegration_Persistence_TCPClientInterfaceSurvivesRestart`

**Root cause (same underlying issue as Category 1):**  
These tests start rnsd with `share_instance = Yes` and configure specific interfaces. The new rnsd instance connects to the pre-existing system-wide shared instance instead of starting its own. When `rnstatus --json` queries for interface stats, `reticulum.go` line 3055–3059 calls `getRPCClient()`, which fails with the authentication error above. The function returns an empty `map[string]any{}` — no `"interfaces"` key is present.

The `findInterfaceByShortNameRNSD()` test helper at line 177–193 of `rnsd_integration_test.go` unconditionally type-asserts `stats["interfaces"].([]any)`, which panics when the key is absent or `nil`.

---

### Category 3: Validation Tests Return Exit -1 Instead of Exit 1 (5 tests)

**Error:** `expected exit 1, got -1`  
**Output:** `[2026-05-20 18:53:19] [Warning] Started rnsd version 1.1.5 connected to another shared local instance...`

**Failing tests:**
1. `TestRNSDIntegration_ValidationInvalidInterfaceTypeExits1` (line 1290–1292)
2. `TestRNSDIntegration_ValidationInvalidUDPListenPortExits1` (line 1435)
3. `TestRNSDIntegration_ValidationInvalidTCPClientTargetPortExits1` (line 1464)
4. `TestRNSDIntegration_ValidationInvalidTCPServerConfigExits1` (line 1492)
5. `TestRNSDIntegration_ValidationPipeMissingCommandExits1` (line 1519)

**Root cause:**  
These tests configure deliberately broken interface settings and expect `rnsd` to fail with exit code 1 when trying to start those interfaces. However, these test configs do **not** set `share_instance = Yes`, so `reticulum.go` `startLocalInterface()` (line 1118) begins in standalone mode, but:

1. `ifaces.StartLocalInterfaceServer()` fails (port/socket in use by the pre-existing system instance).
2. `ifaces.ConnectLocalInterfaceClient()` **succeeds** — connecting to the pre-existing system rnsd.
3. `IsConnectedToSharedInstance` is set to `true` (line 1232).
4. Since it's connected, `synthesizeConfiguredInterfaces()` is skipped (line 582: only runs when `!r.IsConnectedToSharedInstance`).
5. The broken interface config is never processed, so no error occurs.
6. The process runs until the test context expires and kills it with SIGKILL, returning exit code `-1`.

**Source location:** `~/go-reticulum/rns/reticulum.go`, function `startLocalInterface()` (lines 1117–1247), and the guard at line 582:
```go
if (r.IsSharedInstance || r.IsStandaloneInstance) && !r.IsConnectedToSharedInstance {
```

---

## Additional Observations

### Pre-existing System State
A system-wide Reticulum shared instance is running:
```
PID 85452: /Users/niklaswoj/go-reticulum/rnsd
Config: ~/.reticulum/config (share_instance = Yes)
```
And a Docker test container from a prior run:
```
PID 79374: docker run --name go-test-output ...
```
These interfere with all integration tests that use `share_instance`.

### Data Race Potential (noted but not observed)
- `~/go-reticulum/rns/reticulum.go` uses `sync.Mutex` for `sharedInstanceMu` but several tests start concurrent rnsd instances with overlapping lifetimes.

### Test Assertion Granularity
- `findInterfaceByShortNameRNSD()` at `rnsd_integration_test.go:181` uses `t.Fatalf` (hard abort) when interfaces are missing. A soft `t.Skipf` or `t.Errorf` would provide better diagnostic output.

---

## Recommendations

### Short-term (fix test isolation)
1. **Kill the pre-existing rnsd before running tests**, OR set the `HOME`/`RNS_CONFIG` environment variable in tests to prevent cross-contamination.
2. **Add a cleanup step** in `TestMain()` that checks for pre-existing shared instances.

### Medium-term (improve robustness)
3. In `startLocalInterface()`: when `ShareInstance` is not set but connection to an existing instance succeeds, consider checking whether the existing instance's config matches expectations, or warn more loudly.
4. In `findInterfaceByShortNameRNSD()`: use `t.Skipf` with diagnostic output when `stats["interfaces"]` is nil/missing instead of `t.Fatalf`.

### Long-term (architectural)
5. Introduce an explicit test-only mode in `rnsd` (maybe `--test-isolate`) that forces `IsStandaloneInstance` even when a shared instance is available.
6. Use unique ephemeral UNIX socket paths or TCP ports per test via `cmdtest.AcquireLock()` to avoid cross-test interference on the shared instance socket.
