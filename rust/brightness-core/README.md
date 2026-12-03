# Experimental Rust brightness core

This crate implements custom curve validation and interpolation without accessing
the camera, screen, settings, or desktop UI. The desktop application currently
uses the Python implementation in src/room_brightness/comfort.py.

From the repository root, run:

```powershell
cargo test --manifest-path rust/brightness-core/Cargo.toml
```

The crate covers only the requested target before stability checks and manual
override. Device operations, scheduling, and the Python bridge are future stages.
