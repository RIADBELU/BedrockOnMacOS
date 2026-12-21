# Unified authentication implementation checkpoint

Updated: 2026-11-19. Starting source: `83ef14f`.

## Goal

One Microsoft sign-in per account covers Store acquisition and licensing and
Xbox gameplay, built on a fork of the pinned, patched Xodus source. It never
silently falls back to Xodus's original sign-in, and Keychain prompts don't
repeat across updates.

## Background


## Implementation direction

Use a reproducibly staged internal fork of the pinned, patched Xodus source.
Keep its Store/device/RST2, licensing, download and decryption logic. Replace
direct Keychain access with private credential snapshots controlled by a
Blockintosh broker and a native credential owner. Reuse the shared-session
OAuth code + PKCE approach for the existing Xbox client; an OIDC ID token is
not a substitute for these Store/Xbox tokens.

Use an explicit experimental path until the core is compiled and live-account
checks pass. That path must refuse missing capabilities instead of reverting
to old Xodus/device-code authentication. Shipping builds must not be overwritten
with an unvalidated candidate.

## Environment and verification so far

- Current repository was clean apart from the previous review document.
- Swift 6.4.2 is available and the native vault compiles for macOS 15.4.
- Rust was initially absent from normal paths. A temporary official nightly
  was installed under `/private/tmp/blockintosh-{rustup,cargo}`. The repo's
  existing isolated toolchain was subsequently found under
  `artifacts/release-066/toolchain`; the build script now discovers it.
- Local upstream Xodus already contains the repository's expected patches;
  do not reset it or mistake those existing changes for new work.
- An OIDC architecture proposed during research is not proof that a newly
  registered OIDC client can get Store credentials.
- No actual account credentials or user Keychain entries have been read.

## Implemented

- `native/BlockintoshAuth/main.swift`: one versioned native Keychain vault per
  account, containing Store credentials and Xbox refresh material. New service:
  `dev.blockintosh.accounts.v1`. UUID plus data-root hash isolates each account.
  Status probes forbid interaction and do not request secret data. `validate`
  performs pure validation without touching Keychain.
- `native/BlockintoshCore`: internal GPL-3.0 Store engine fork overlay, retaining
  pinned Xodus licensing/acquisition/decryption logic. It adds Avery's PKCE
  shared-session patch and replaces direct Keychain access with bounded private
  input/output snapshot pipes. Credential descriptors are close-on-exec for
  Wine descendants. The built engine refuses missing transport.
- `scripts/launcher_auth.py`: capability negotiation, process cancellation,
  Store and Xbox authorization, strict XUID matching, private snapshot transport,
  one vault commit after online preparation, duplicate-account rebinding, and
  recovery of unfinished transactions using credential-free journal files.
  No fallback to the old Xodus auth or Xbox device codes.
- Both sign-in modes use the broker and Xodus-derived engine. Unified mode is
  the default and links Store + Xbox in one flow; the persisted onboarding and
  Settings choice selects separate Store and Xbox flows instead. Xbox renewal
  continues through the existing native game integration; rotated host refresh
  material is written to the broker vault.
- `scripts/build-unified-auth.py`: source staging from the pinned Git archive,
  digest checks on existing patches, fork overlay, vault signing and engine build.
- `scripts/package-unified-auth.py`: a separate test app with the current pinned
  runtime, the new binaries, current backend scripts and corresponding engine
  source. It removes the old CLI from that candidate. Packaged metadata forces
  unified mode even if the environment flag is absent.
- `scripts/build-unified-auth-launcher.py` and conditional Swift UI: the test
  app describes one Microsoft sign-in, uses a combined refresh/removal action,
  and removes the redundant Store-only account button. The launcher is freshly
  compiled from current Swift sources. Onboarding and Settings offer unified
  versus separate Store/Xbox sign-in, with unified mode as the default.
- Source opt-in: `BOM_UNIFIED_AUTH=1`. Both this flag and a packaged unified app
  default to `~/Library/Application Support/Blockintosh-UnifiedAuth-Test`.
  `BOM_DATA_DIR` remains an explicit override. Normal builds retain their old
  data root and current authentication until the experiment is validated.

## Build and verification

Engine release compilation passed with the temporary nightly, static OpenSSL
from the existing pinned bottle, existing protoc and existing CMake. The
engine links only system libraries/frameworks and declares macOS 15.4 minimum.
Both new binaries are currently **ad hoc signed for local testing**.

- Rust engine tests: **21 passed, 1 ignored** (the existing ignored test is not
  counted as live validation).
- Focused broker tests: **21 passed**, including real large-snapshot subprocess
  transport, child termination, strict identity validation, rollback, duplicate
  profile/store rebinding, pending transaction recovery, source-mode isolation,
  compiled-engine refusal of missing private credentials, and pure native vault
  validation. No real account or Keychain item is accessed by these tests.
- Final full Python suite: **644 passed** with `TMPDIR=/private/tmp` and local
  socket access. The default `/var` temp alias
  caused unrelated path-normalization failures; the restricted environment
  blocked the existing Discord socket test. A baseline run reproduces that
  socket restriction. Log: `artifacts/unified-auth/python-suite-final.log`.
- Real compiled-engine capability negotiation passed. A synthetic CLEP
  operation round-tripped the private Store snapshot without provisioning a
  device or touching Keychain.
- Native launcher UI release compilation passed using the packaged Sparkle
  framework and macOS 26.5 SDK, targeting macOS 15.4. Existing deprecation
  warnings remain. No new package dependency was introduced.
- Reconstructing the fork from its pinned archive, patches and overlay produced
  exactly the same **158 source files** as the compiled and packaged tree.
- Packaged backend checks passed: unified mode is forced by metadata even with
  the environment flag absent, default data is isolated, wrapper protocol is 1,
  the old CLI is absent, updates are disabled and corresponding source is present.
  Both new binary signatures, the app signature and the unchanged original b82
  app signature were verified.

Build logs are in ignored `artifacts/unified-auth/`. Current built binaries:
`BlockintoshAuth`, `blockintosh-engine`, `blockintosh-core`. The wrapper chooses
the packaged Python when present, so it does not depend on the build machine's
Python path in the test app.

## Rebuild commands

Run from the repository root, using a Python with the existing launcher
dependencies for its tests. The staging command refuses to overwrite an
existing staged source directory; retain/move it aside deliberately when
changing the fork overlay.

```sh
python3 -B scripts/build-unified-auth.py --stage-only
python3 -B scripts/build-unified-auth.py --build-staged --ad-hoc
python3 -B scripts/build-unified-auth.py --build-staged --ad-hoc --test
python3 -B scripts/build-unified-auth-launcher.py --base-app artifacts/release-0682/Blockintosh.app
python3 -B scripts/package-unified-auth.py --base-app artifacts/release-0682/Blockintosh.app
```

For release credential signing, replace `--ad-hoc` with `--identity` and the
actual Developer ID identity. The new helper uses identifier `dev.blockintosh.auth`.
Do not weaken its designated requirement to make ad hoc binaries share access.

## Deliverable

`artifacts/Blockintosh Unified Auth.app`, based on the current b82 runtime.
User instructions are in `docs/unified-auth.md`. The app is an experimental
local build with a separate bundle ID, disabled updates and separate default
data. Open its setup sign-in or **Accounts → Add Account**.

## Remaining validation / limitations

1. 2026-11-19: a live Microsoft sign-in in the test app signed in both Store
   and Xbox from one sign-in. An extra Microsoft consent page can be normal;
   a device code is not a fallback in this implementation.
2. Confirm same-account identity, entitlement, download/decryption, game sign-in,
   server join, friends/Realms, long-session token renewal, account switching and
   sign-out. This work has not established these live outcomes.
3. Release signing and changed-build Keychain continuity remain unverified.
   Rebuild the credential owner consistently with an actual Developer ID using
   `--identity`, then test a changed new build reading an item created by the
   previous build. An ad hoc test app cannot establish the update-prompt fix.
4. Legacy credential migration is deliberately not automatic. Unified sign-in
   reauthorizes into the new vault; old credentials remain available to the
   original app, and this path does not read them. Replaced broker accounts are
   cleaned up after publication; their old online caches are invalidated.
5. This retains Xodus-derived protocol/acquisition code. It removes the old
   independent auth/credential owner from the experimental path; it is not a
   clean-room rewrite or an OIDC-only Store implementation.
6. Native UI inspection could not be completed because the computer-use tool
   failed to connect. UI compilation and packaged backend checks passed; a live
   visual check remains part of opening the app. The tool did not establish any
   Microsoft sign-in outcome.

Protocol context: Microsoft's [ID token guidance](https://learn.microsoft.com/en-us/entra/identity-platform/id-tokens)
distinguishes identity from API authorization. Apple's
[code-signing guidance](https://developer.apple.com/library/archive/technotes/tn2206/)
explains application identity and Keychain designated requirements.

During implementation no live account was signed in and no original user Keychain item was
read or deleted. No release app was replaced or published.
