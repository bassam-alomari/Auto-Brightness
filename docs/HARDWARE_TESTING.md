# Manual hardware verification

Tests use synthetic images and mock hardware/registry access. Run these checks on the actual device before claiming measured accuracy or compatibility.

## Comparing Windows releases

Use the same device, camera, display and power mode for both builds. For the
startup smoke path, run:

    python -m room_brightness.startup_benchmark NEW.exe --baseline OLD.exe

For first automatic adjustment and camera active time, record equal-duration
sessions with the same lighting sequence after a fresh launch each time.
Export diagnostics from both builds and append
`--reports baseline.json candidate.json` to the command. Both reports must
include session performance metrics. Startup smoke timing includes app
initialization and its built-in smoke-test delay.

Use `--scenario stable-room-5m` to identify the comparison. After a fresh
launch, start automatic control with the lamp on, switch it off 30 seconds
later, switch it on after two minutes, then stop and export at minute five.
Repeat in the opposite build order. Record camera active seconds per minute,
first verified adjustment, camera and screen models, power mode and connection.
The rate uses total application uptime. Keep pre-start and post-stop time
similar in both runs. Camera active time is not a power measurement.

## Windows

- [ ] Install, launch, select the correct named camera and press Start once.
- [ ] Observe the short brightness verification and restoration.
- [ ] Confirm no dim/bright calibration steps are required.
- [ ] Change room lighting while screen content stays stable; check gradual adaptation.
- [ ] Keep room lighting stable and switch screen content light/dark; check for unwanted feedback.
- [ ] Move your face or introduce an isolated bright patch; check that this does not dominate readings.
- [ ] Record whether exposure metadata is available, along with driver/model details.
- [ ] Adjust brightness manually from Windows; confirm the manual hold and no opposing writes.
- [ ] After the hold, confirm a fresh reference preserves the chosen level in unchanged room lighting.
- [ ] Set manual brightness below 10%; confirm no automatic increase until it is raised.
- [ ] Switch app language/theme explicitly and reopen; verify persistence.
- [ ] Select System, change Windows app color mode and UI-language override; verify live following where Windows exposes the change.
- [ ] Switch keyboard input language only; confirm it is not treated as an intentional UI-language change.
- [ ] Navigate settings by keyboard; check focus, small-window scrolling, Arabic alignment and both color schemes.
- [ ] Enable sign-in launch explicitly, sign out/in and confirm the visible app opens with the camera off.
- [ ] Disable sign-in launch and confirm only this app's registration is removed.
- [ ] Press Stop during capture; confirm capture exits and restoration respects the latest manual choice.
- [ ] Disconnect/reorder cameras; confirm the app stops before capturing another device.
- [ ] With automatic mode active, open a video call that takes exclusive camera access.
      Verify that the last brightness is retained when camera capture fails, retry
      intervals increase, and Retry camera now takes a fresh reading after the call.
      Repeat with a camera that supports shared capture and record the difference.
- [ ] Confirm camera indicators turn off between bursts and during manual hold.
- [ ] Check AC/battery intervals and measure total CPU/power use separately from image-analysis timings.

Record failed checks as well as successful ones. Restore brightness manually if restoration cannot be confirmed.

### Compare camera curves

With room lighting fixed, alternate between a white page and a dark page ten
times. Record unexpected automatic writes and the largest change. Repeat with
screen content fixed and switch a room lamp on and off. Record time to the
first verified change and time to settle. Repeat each run with the same camera,
display, comfort limits, theme and power mode before comparing curves.

Export a local diagnostics report (or extract diagnostics.json from the problem
bundle) and compare recent readings without opening the camera or writing to a
display:

    python -m room_brightness --compare-curve diagnostics.json steady

The candidate column is the raw curve target. The recorded target may include
runtime protections. Use the comparison to inspect sensitivity, then use the
physical run to check the effect of those protections.


## Linux preview

Record the distribution, kernel, desktop session (Wayland or X11), camera model,
laptop/backlight driver, external screen model and connector, and ddcutil version.
Use the read-only compatibility check first. The preview defaults to monitor-only
mode. Record the app version and mark each case passed, failed, or unavailable.

- [ ] Run the read-only check on the built-in backlight and an external DDC/CI screen.
- [ ] Run the setup checklist and compare each device status with the actual
  connection and access permissions. Recheck the affected display during a session.
- [ ] Export saved preferences and re-import the file. Cancel the preview once
  and verify the existing settings stay intact.
- [ ] Try a proposed brightness, wait for the timer, and verify the exact
  original hardware level. Repeat with Stop, Keep, and a manual adjustment.
- [ ] Run the explicit write-and-restore check and verify the original native level
  on both devices. Record any error or failed restoration.
- [ ] Record dim and bright samples and choose the matching brightness limits.
  Preview both conditions, save, restart, and confirm each display keeps its profile.
- [ ] Select an external display individually and leave another unchecked. Start
  with the saved primary external display unplugged and verify that the selected
  internal screen works while the primary waits. Reconnect the primary.
- [ ] Save a calibration using one camera, select a second camera, and verify
  that switching back restores the original calibration. Preview a proposed
  change and verify that both values use the same light reading.
- [ ] Enable control of the additional listed displays and confirm that unplugging
  the external screen leaves the built-in display working. Reconnect the original
  screen and confirm it gets a fresh reading before writing. Repeat with a manual
  brightness change while disconnected and verify the manual value is respected.
- [ ] Suspend and resume during a capture pair. Confirm that the previous readings
  are discarded. Disconnect the selected camera and test Stop while waiting.

- [ ] Pause from the window and the system tray. Confirm automatic writes pause,
  resuming takes a fresh reading, and Stop works while the session is paused.
- [ ] Connect a new monitor during a session. Verify that it appears, remains
  untouched until selected, and receives its own target after joining.
- [ ] Verify that the recent events list shows manual holds and reconnects.
- [ ] Enable gradual brightness and compare the number of write attempts and
  the time to reach a steady target with the option disabled. Use the same
  display, light change, power source and starting brightness for each run.

### Compare camera polling and response

Use the same camera and display, keep screen content constant and repeat on AC and
battery. Substitute detected device paths in the following read-only commands:

```sh
room-brightness-linux --camera /dev/v4l/by-id/YOUR_CAMERA --backlight /sys/class/backlight/YOUR_BACKLIGHT --watch --metrics > adaptive.jsonl
room-brightness-linux --camera /dev/v4l/by-id/YOUR_CAMERA --backlight /sys/class/backlight/YOUR_BACKLIGHT --watch --metrics --fixed-interval > fixed.jsonl
```

Keep the light steady long enough for three settled cycles. At a recorded elapsed
time, change the room light and hold it steady. Stop after the target responds.
Compare capture attempts over equal elapsed windows, and subtract the elapsed
time of the light change from the elapsed time of the first changed target.
Repeat three times per mode and report the median and largest delay. The metric
counts capture attempts, including attempts discarded during recovery. It is
not a battery-drain or camera-driver power measurement. To compare writes,
repeat with `--apply --restore` and compare `brightness_write_attempts` with and
without `--gradual` over the same number of completed cycles.

| Device | AC/battery | Mode | Attempts/min | Median delay | Largest delay | Result |
| --- | --- | --- | --- | --- | --- | --- |
| | | Adaptive | | | | |
| | | Fixed | | | | |
