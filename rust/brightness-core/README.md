# Experimental Rust brightness core

This crate implements custom curve validation, interpolation, and stability checks without accessing
the camera, screen, settings, or desktop UI. The desktop application uses the Python implementation by default.
The [experimental Python bridge](../python-bridge/README.md) allows comparisons
against the Rust implementation.

From the repository root, run:

```powershell
cargo test --manifest-path rust/brightness-core/Cargo.toml
```

The caller supplies each reading and its current brightness. Device operations,
scheduling, and manual override remain in the desktop application.
