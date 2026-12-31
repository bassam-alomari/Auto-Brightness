# 0.11.21

- Save pending external brightness restoration across app restarts.
- Resume interrupted installer downloads and verify the complete file before installation.
- Show recent DDC/CI timings and timeout counts per external display.

# 0.11.20

- Retry failed external brightness restoration while preserving manual changes.
- Cap the total time for DDC/CI transitions and discard unfinished readings on suspend.
- Show the age of the last reliable light reading and flag when it needs refreshing.
- Extend Windows Sandbox validation for updates started from the installed app.
- Track DDC/CI read, write and Stop completion times.

# 0.11.19

- Restore external screen brightness independently when stopping.
- Limit discovery waits and probe external displays independently.
- Back off recurring monitor write failures and check reconnects directly.
- Check packaged startup with saved custom curves and display profiles.
- Show the most recent reliable light reading alongside the active brightness reason.

# 0.11.18

- Bound Windows DDC/CI requests so a stalled monitor does not block a healthy one.
- Reuse PowerShell for internal display control with a standalone fallback.
- Allow completion of first setup without a camera preview.
- Expand Windows upgrade validation to cover restart and startup-failure rollback.
- Verify the packaged Linux desktop under X11 and Wayland on Ubuntu and Debian.
- Add a stalled-driver regression check for display response time.


# 0.11.17

- Add an opt-in persistent PowerShell worker for faster Windows internal display reads.
- Run secondary display requests independently and cancel pending writes when their session ends.
- Preview the current and suggested brightness during first setup without writing to the display.
- Verify startup from the installed Windows executable before committing an upgrade.
- Validate the Linux wheel on Ubuntu and Debian and document installation and device access.

# 0.11.16

- Cancel auxiliary camera readings when the automatic session or camera source changes.
- Explain screen brightness and restoration failures with per-display recovery hints.
- Offer a dedicated undo for the latest settings import during the current session.
- Fix Windows console output for performance comparisons and add JSON export.
- Document per-device Windows upgrade and hardware compatibility checks.

# 0.11.15

- Keep camera handoff brightness gradual until convergence or a manual adjustment.
- Preview display changes before importing settings and include device assignments in undo.
- Space out retries for failing auxiliary cameras and show the remaining wait.
- Compare camera activity per minute and label repeatable performance scenarios.
- Add an isolated Windows tray upgrade validation procedure and hardware acceptance notes.

# 0.11.14

- Limit brightness steps during the transition back to the primary camera.
- Review interrupted low-brightness trials directly from the main dashboard.
- Rotate auxiliary camera priority and show the age of each display's measurement.
- Explicitly remap unmatched backup display and camera settings before importing.
- Compare packaged startup timing and local session performance across builds.

# 0.11.13

- Probe the primary Windows camera while the backup is active and switch back after two stable readings.
- Save recovery information for interrupted low brightness trials and offer a guarded restore.
- Sample cameras for additional displays in the background and skip stale measurements.
- Show low-brightness confirmation on another monitor when its Windows display route is known.
- Repeat LED timing checks and offer a reversible, camera-specific timing recommendation.
- Optionally export display profiles, camera assignments, and hold notifications with device matching on import.

# 0.11.12

- Restore the previous tray brightness unless a setting below 10% is confirmed.
- Allow choosing a backup camera for external-display sessions when the main camera becomes unavailable.
- Allow choosing a separate camera for each additional display.
- Offer an optional hold expiry notification and extend a display hold from Quick controls.
- Reset brightness limits and curves independently per display, with undo in the reset dialog.
- Compare camera sampling cadences under steady LED lighting without changing brightness settings.

# 0.11.11

- Add Windows light sensor detection, lux readings, and optional camera-free control in Settings.
- Let users choose a brightness hold duration and resume each display individually from the Windows tray.
- Add a dark-page and white-page camera reflection check to quick calibration.
- Show when individual displays are waiting to reconnect and space out retries for unresponsive displays.
- Space out repeated camera retries during calls and allow a manual retry from the tray.
- Add a copyable, read-only Linux display diagnostic with DDC/CI and device-access details.

# 0.11.10

- Hold brightness when the camera is unavailable and retry with a fresh reading. Report a disconnected camera separately.
- Add quick calibration with two room light readings and a preview before saving.
- Require unambiguous device identity and read the selected display before resuming control.
- Add an experimental Windows ambient light sensor command for camera-free brightness control.
- Add a display picker, brightness slider, and three-minute manual hold to Windows tray controls.
- Show monitor names when available and report missing ddcutil, permissions, and DDC/CI errors in the Linux preview.


# 0.11.9

- Smooth the default camera brightness curve in dim rooms and migrate unchanged older defaults.
- Explain the last brightness decision in the dashboard and include the reason in local diagnostics.

# 0.11.8

- Add the Steady room light preset for more gradual camera-based brightness changes.
- Confirm large changes in the same direction and reject invalid camera frames.
- Preserve measured camera gain across capture bursts.
- Export median and p95 stage timings, and discard invalid timing samples.
- Compare saved diagnostics against a brightness preset offline with --compare-curve.
- Document repeatable hardware checks and update the English and Arabic download and curve guides.


# 0.11.7

- Start the first automatic camera reading immediately after display verification while preserving paired measurements.
- Show start-to-first-change and stage timings. Camera worker reuse remains opt-in.
- Reduce stationary Liquid Glass desktop sampling and skip unchanged redraws.
- Refresh the Windows dashboard with Screens and Camera tabs, a shared animated glass lens, and compact status.
- Keep dropdowns readable and scrollable within the application window at all transparency levels.

# 0.11.6

- Lower the default screen brightness target for dark camera readings and migrate the previous default curve. User-edited curves are preserved.
- Match rounded settings tabs to the Liquid Glass theme.

# 0.11.5

- Verify and launch the Windows installer in the background so the update dialog stays responsive.
- Start installation outside the app directory and briefly retry temporary sharing violations while moving app folders.
- Round each settings tab and separate adjacent tabs visually.

# 0.11.3

- Pause Linux automatic brightness for 15 minutes from the tray or window and resume with fresh measurements.
- Discover newly connected displays during a session and add them only after selection.
- Show the last 30 brightness events in the Linux window.
- Offer gradual brightness changes and report write attempts for comparison.
- Keep Linux in preview pending tests on physical camera and display hardware.

# 0.11.2

- Guide first-time Linux setup with read-only camera and per-display device checks.
- Recheck displays during an active session without stopping healthy displays.
- Export saved Linux settings and preview a backup before importing.
- Try the proposed brightness on the selected display for eight seconds, with automatic restoration or an explicit Keep action.
- Keep Stop and session controls visible in shorter windows.
- Continue to treat Linux as a preview pending verification on physical camera and display hardware.

# 0.11.1

- Choose individual additional displays in the Linux preview and retain those choices.
- Start available displays while a disconnected primary external display waits to reconnect.
- Store light calibration by camera and display, with migration of the previous saved camera's calibration.
- Compare saved and proposed brightness using the same camera measurement.
- Verify the packaged Linux window with simulated devices. Physical hardware verification remains pending.

# 0.11.0

- Add opt-in Linux control of detected displays using one camera reading pair per cycle, with separate brightness profiles and independent handling of disconnected screens.
- Calibrate Linux display profiles with dim and bright samples, preview the predicted brightness, and save the profile explicitly.
- Add a fixed-interval comparison mode and camera-attempt metrics to the Linux CLI.
- Keep Linux in preview pending verification of camera capture, backlight and DDC/CI behavior on physical hardware.

See the [hardware verification checklist](docs/HARDWARE_TESTING.md).

# 0.10.1

- Verify camera identity inside the capture subprocess, preserving two readings per cycle.
- Reuse validated secondary display profiles until their inputs change.
- Repaint live history on new readings or once per second while data is on the chart.
- Reuse the initial CIM query for read-only brightness requests.
- Reuse successful GitHub release checks for 30 seconds.

# 0.10.0

- Validate settings enum types before using them as dictionary keys.
- Keep processing engine events after a callback fails and schedule secondary-display restoration on terminal control errors.
- Recover exposure settling from three stable, high-confidence image levels if exposure metadata disappears.
- Restore a changed option when saving fails and clear stale installer state after a failed update check.
- Preserve both installed app versions if registration fails. Snapshot shortcuts and registry values during registration.
- Publish tagged releases as drafts until both expected Windows assets are present.

See [engineering rebuild status](docs/REBUILD-0.10.0.md) for remaining work.

# 0.9.0

- Hold camera-driven changes while supported exposure/gain metadata changes, until two stable reading cycles. Preserve pair-level exposure changes instead of hiding them in the average; missing metadata is not fabricated.
- Add opt-in control of up to four additional displays with independent limits, curves, manual priority and restore state. Keep explicit display identity in read/write/fade calls; a failed screen does not redirect to another or stop healthy screens.
- Gather bounded, session-local evidence from independent manual adjustments and offer a custom-curve proposal only after three consistent samples. Separate camera/display/power contexts, debounce each context and require review/explicit Save.
- Organize Settings into Brightness, Camera, Screens, Appearance, Updates and Tools. Search spans tabs, reveals matching advanced sections and restores the prior tab when cleared. Updates stays visible without enabling advanced options.
- Add contextual control help, visible warnings and deduplicated notifications in normal desktop sessions. Tests do not emit native notifications.
- Extract the actual install transaction into shared C# code, exercise 16 real isolated file-system scenarios before packaging, and prepare an offline Windows Sandbox validation configuration/manual acceptance checklist.
- Audit fixes: classify external-monitor readback failures before generic disconnection, stop retrying verification failures, reject boolean/invalid brightness inputs before native calls, block display changes while old restoration is pending, clear idle verification restore state, preserve explicit internal routing during fade cancellation, snapshot worker-owned status for GUI/report reads, and remove recognized previous installations during current-version uninstall.

# 0.8.0

- Flag repeatedly near-black, nearly textureless camera pairs as possibly covered and hold brightness. The message explicitly allows extreme room darkness; no physical-shutter recognition is claimed. Manual priority and confidence rules remain in force.
- Add opt-in independent full AC/battery curves, preserved per camera and in portable settings. Select the active curve each reading cycle; comparison/calibration saves to the chosen power source when enabled.
- Add a one-minute trial for common brightness limits, a shared curve and cover protection. Runtime changes are not persisted until Keep; expiry/Stop/Exit revert them. Keep/revert stop automatic mode, wait for serialized work and preserve manual-override detection if restoration is deferred by a lock/pause.
- Show last image level, raw curve target, guarded target and current display value separately.
- Add tray quick controls for current brightness, Start/Stop, pause/resume and usage profiles. Single-click opens the panel; double-click opens the main window.
- Keep one recognized previous installed app and provide an explicit local rollback action. Validate installation location/markers, wait for exit, swap directories and re-register the previous version. Preserve a pre-rollback preferences copy; older versions may not understand new fields.
- Add review-before-export problem ZIP containing a redacted diagnostic JSON and issue template. No images, device names, paths, raw errors or automatic upload.

# 0.7.0

- Add default-on checks at normal launch and daily, opt-in automatic download, version/release-note UI, progress/cancel, and explicit install/restart. Only this repository's stable Windows installer asset is accepted, with bounded HTTPS redirects, declared size, PE header and GitHub-provided SHA-256 checks. Recheck the file immediately before launch; failed downloads leave the current app intact.
- Stage installer files on the destination volume, wait for the requesting process to exit, preserve personal data outside the app directory, and attempt directory rollback on installation/registration failure. Actual installer replacement is not exercised by mocked unit tests.
- Publish Windows downloads to tagged GitHub Releases after passing checks/build; require repository Actions write permission.
- Add opt-in remembered automatic operation after launch/sign-in, requiring completed setup and exact camera discovery. Default remains manual Start for camera access. Explicit Stop cancels future continuation.
- Save up to twenty per-camera curve/metering profiles. Do not silently select another camera when a saved identity disappears.
- Wait for the selected display/camera on recoverable display failures and retry read-only discovery every ten seconds; reverify before resuming and respect other pause reasons and Stop. Existing camera-contention retry remains in place.
- Add pause until the next occurrence of a chosen local time, or until AC power is detected. Other pause reasons still block resume.
- Add twenty session-local undo steps for successfully saved portable preferences, preserving device/startup identity; keep curve undo and backup recovery.
- Name standard controls for accessibility, associate nearby labels and support keyboard focus; add opt-in reduced switch motion and prevent wheel edits in the time picker.

# 0.6.0

- Add a three-reading guided calibration with monotonic curve validation, dry comparison and explicit transactional Save; preserve curve undo.
- Add optional spatial rejection of the central image and isolated extreme tiles, with excluded areas darkened in requested previews. This is a heuristic, not face recognition or calibrated lux.
- Add optional directional transitions: brighten in 1s, dim in 8s; retain stability confirmation, limits and manual priority.
- Add opt-in foreground-executable pause rules using basenames only. Preserve lock/sleep/timed reasons and Stop cancellation. Poll at the existing 1.5s environment interval; access failures retain a known pause.
- Compare current and proposed preset/calibrated curves with the same simulated reading before saving, without camera/display writes.
- Add separate read-only camera/display compatibility checks and an explicit reversible display-control test, with restoration failures called out.
- Add bounded in-memory app CPU/working-set and completed-camera capture time/CPU counters. Limit expensive frame analysis to at most one per 150ms while retaining warmup/capture budgets; no preview encoding unless requested.

# 0.5.0

- Offer an explicit save-to-curve action after a successful manual adjustment with a reliable light reading less than one minute old. Expire stale suggestions and preserve curve validation and undo history.
- Add 15/30/60-minute pause and Resume now to the tray menu, with availability updated when opened.
- Show the reason for held brightness in the main status area, including remaining manual-priority time.
- Preview themes and glass transparency in a separate sample without saving or touching hardware; explicitly Save or Cancel.
- Stack panels in narrow windows, lower the minimum window size, and preserve Arabic right-to-left alignment.

# 0.4.0

- Simplify Settings with basic sections, a session-local advanced toggle, and accent/Arabic-tolerant search that reveals matching advanced sections.
- Add a hardware-free curve preview using a snapshot of the current curve and limits; simulated readings never change settings, capture images, or write brightness.
- Add 15/30/60-minute automatic-mode pauses, a countdown, and Resume now. Pausing cancels camera/control work without restoring the old brightness.
- Stop cancels pending timed resume; expiry waits for lock/sleep reasons to clear. Manual brightness changes made during a pause retain priority on resume.

# 0.3.1

- Keep the last ten changed settings snapshots locally and recover the newest valid snapshot when current settings are missing or corrupt.
- Add preview and explicit restoration of backups, preserving camera/display identity and sign-in startup choices.
- Add a reviewable diagnostic JSON report with bounded recent readings and categorized errors; omit images, device names, paths, raw errors, and automatic uploads.
- Stop retrying camera permission failures as if they were temporary camera contention.
- Apply imported/profile settings to runtime only after disk persistence succeeds, and clean up interrupted atomic writes.

# 0.3.0

- Add first-run setup with camera/display selection, comfort limits, and a reversible display-control test.
- Add camera metering-region selection with an in-memory preview and region-aware child sampling.
- Keep brightness during camera contention/disconnection and retry quietly with capped backoff; Stop cancels retries.
- Export/import/reset portable preferences without device identities, startup registration, or local paths.
- Keep up to 20 saved curve revisions and restore the last revision with Undo.
- Add optional global start/stop and open-window keyboard shortcuts with conflict detection and cleanup.
- Add Work, Gaming, Night, and named custom usage profiles.
- Check published GitHub releases on demand and open the validated download page; no automatic installation.
- Support capability-gated DDC/CI external monitors, verified writes, and independent settings per selected display.
- Optionally reduce sampling frequency during stable light/brightness, with configurable AC/battery maximum intervals.

# 0.2.0

- Ignore unreliable or disagreeing light readings; require two cycles for large brightness changes and ignore small differences.
- Add calm, balanced, and fast transitions, requested through the Windows display driver.
- Add a draggable custom curve editor with add/remove points and reset.
- Save an explicitly confirmed manual brightness preference into the custom curve, with monotonic validation.
- Add separate optional AC and battery brightness limits.
- Pause camera/control work while locked or sleeping, and resume only if automatic mode was previously active.
- Add a rolling one-minute light, target, and actual-brightness chart, plus clearer diagnostic explanations.
- Package a standalone Windows portable app and per-user installer, desktop/Start menu shortcuts, and uninstaller.

# 0.1.0

First public release of Auto Brightness.

- Adjust screen brightness from the average of two camera light readings, with smooth transitions and configurable brightness limits.
- Default custom curve: image 15 → 50%, 20 → 70%, 25 → 90%, and 27 → 100%; readings of 12 or less use the configured minimum.
- Include ten brightness curves, multiple themes, glass transparency, and the new app logo.
- Support English, Arabic with dialect options, Spanish, French, German, Portuguese, Chinese, and Hindi.
- Default sampling intervals: five seconds on AC power and ten seconds on battery.
- Include system-tray controls, optional launch at Windows sign-in, setup scripts, documentation, and automated checks.
