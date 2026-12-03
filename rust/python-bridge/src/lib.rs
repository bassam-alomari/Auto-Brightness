// PyO3 0.22 generates a PyErr conversion that newer Clippy flags.
#![allow(clippy::useless_conversion)]

use autobrightness_core::Curve;
use pyo3::exceptions::PyValueError;
use pyo3::prelude::*;

#[pyfunction]
fn target(level: f64, low: u8, high: u8, points: Vec<(f64, f64)>) -> PyResult<u8> {
    let curve =
        Curve::new(&points).ok_or_else(|| PyValueError::new_err("Invalid brightness curve."))?;
    curve
        .target(level, low, high)
        .ok_or_else(|| PyValueError::new_err("Invalid camera reading or brightness limits."))
}

#[pymodule]
fn _autobrightness_rust(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(target, module)?)?;
    Ok(())
}
