# Experimental Rust brightness core

This crate implements custom curve validation and interpolation without accessing
the camera, screen, settings, or desktop UI. The desktop application uses the Python implementation by default.
The [experimental Python bridge](../python-bridge/README.md) allows comparisons
against the Rust implementation.

From the repository root, run:

```powershell
cargo test --manifest-path rust/brightness-core/Cargo.toml
```

The crate covers only the requested target before stability checks and manual
override. Device operations and scheduling are outside this crate.
