// PyO3 0.22 generates a PyErr conversion that newer Clippy flags.
#![allow(clippy::useless_conversion)]

use autobrightness_core::{Curve, GuardInput, Stability};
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

type Reading = (u8, f64, Option<f64>, bool, u8);
type Decision = (u8, Option<u8>, u32, &'static str);

#[pyfunction]
fn decide_curve(
    level: f64,
    limits: (u8, u8),
    points: Vec<(f64, f64)>,
    reading: Reading,
    pending: (Option<u8>, u32),
) -> PyResult<Decision> {
    let wanted = target(level, limits.0, limits.1, points)?;
    let (current, confidence, pair_difference, enabled, deadband) = reading;
    let mut stability = Stability {
        pending: pending.0,
        count: pending.1,
    };
    let (value, reason) = stability.decide(
        wanted,
        GuardInput {
            current,
            confidence,
            pair_difference,
            enabled,
            deadband,
            limits,
        },
    );
    Ok((value, stability.pending, stability.count, reason))
}

#[pymodule]
fn _autobrightness_rust(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_function(wrap_pyfunction!(target, module)?)?;
    module.add_function(wrap_pyfunction!(decide_curve, module)?)?;
    Ok(())
}
