# Experimental Python bridge

This Windows experiment lets the existing PySide6 app use the Rust custom
brightness curve. Use the same CPython interpreter to build the extension
and run the application. The default backend is Python.

Run from the repository root in PowerShell:

```powershell
$python = (Get-Command python).Source
$env:PYO3_PYTHON = $python
cargo build --release --manifest-path rust/python-bridge/Cargo.toml
$extension = (Resolve-Path rust/python-bridge/target/release).Path
Copy-Item "$extension/_autobrightness_rust.dll" "$extension/_autobrightness_rust.pyd"
$env:PYTHONPATH = "$extension;$(Resolve-Path src);$env:PYTHONPATH"
$env:AUTO_BRIGHTNESS_RUST_CURVE = "1"
& $python -m room_brightness --self-test
& $python -m unittest discover -s tests -q
& $python rust/python-bridge/compare_decisions.py
```

Unset AUTO_BRIGHTNESS_RUST_CURVE to select Python again. Custom curve evaluation and its stability checks are routed together through this bridge. The replay measures decisions with simulated camera readings and immediate display writes. The installer does not package
the experimental extension.
