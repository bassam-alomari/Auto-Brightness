//! Hardware-independent image-to-brightness mapping for Auto Brightness.

/// Current Auto Brightness default curve (camera level, screen percent).
pub const DEFAULT_POINTS: [(f64, f64); 6] = [
    (12.0, 0.0),
    (15.0, 12.0),
    (18.0, 20.0),
    (20.0, 70.0),
    (25.0, 90.0),
    (27.0, 100.0),
];

/// A validated view of a saved custom curve.
pub struct Curve<'a> {
    points: &'a [(f64, f64)],
}

impl<'a> Curve<'a> {
    pub fn new(points: &'a [(f64, f64)]) -> Option<Self> {
        if !(2..=12).contains(&points.len())
            || points[0] != (12.0, 0.0)
            || points.last()?.1 != 100.0
            || !points.iter().all(|&(level, percent)| {
                (12.0..=255.0).contains(&level) && (0.0..=100.0).contains(&percent)
            })
            || !points
                .windows(2)
                .all(|pair| pair[0].0 < pair[1].0 && pair[0].1 <= pair[1].1)
        {
            return None;
        }
        Some(Self { points })
    }

    /// Evaluate the same smooth curve as the Python custom curve.
    pub fn target(&self, level: f64, low: u8, high: u8) -> Option<u8> {
        if !level.is_finite() || low > high || high > 100 {
            return None;
        }
        if level <= self.points[0].0 {
            return Some(low);
        }
        if level >= self.points.last()?.0 {
            return Some(high);
        }
        for (i, pair) in self.points.windows(2).enumerate() {
            let (x0, mut y0) = pair[0];
            let (x1, y1) = pair[1];
            if level <= x1 {
                if i == 0 {
                    y0 = f64::from(low);
                }
                let t = (level - x0) / (x1 - x0);
                let smooth = y0 + (y1 - y0) * t * t * (3.0 - 2.0 * t);
                return Some(
                    smooth
                        .round_ties_even()
                        .clamp(f64::from(low), f64::from(high)) as u8,
                );
            }
        }
        Some(high)
    }
}

/// Pending large change retained between consecutive camera readings.
#[derive(Default)]
pub struct Stability {
    pub pending: Option<u8>,
    pub count: u32,
}

pub struct GuardInput {
    pub current: u8,
    pub confidence: f64,
    pub pair_difference: Option<f64>,
    pub enabled: bool,
    pub deadband: u8,
    pub limits: (u8, u8),
}

impl Stability {
    pub fn decide(&mut self, wanted: u8, reading: GuardInput) -> (u8, &'static str) {
        if !reading.enabled {
            return (wanted, "");
        }
        let difference = wanted.abs_diff(reading.current);
        let reason = if reading.confidence < 0.35 {
            "uncertain"
        } else if reading
            .pair_difference
            .is_some_and(|difference| difference > 6.0)
        {
            "transient"
        } else if difference < reading.deadband
            && wanted != reading.limits.0
            && wanted != reading.limits.1
        {
            "deadband"
        } else {
            if difference >= 15 {
                let repeats = self
                    .pending
                    .is_some_and(|pending| pending.abs_diff(wanted) <= 8);
                self.count = if repeats {
                    self.count.saturating_add(1)
                } else {
                    1
                };
                self.pending = Some(wanted);
                if self.count < 2 {
                    return (reading.current, "confirming_change");
                }
            }
            ""
        };
        self.pending = None;
        self.count = 0;
        if reason.is_empty() {
            (wanted, reason)
        } else {
            (reading.current, reason)
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn matches_default_curve_at_knots_and_in_dark_room() {
        let curve = Curve::new(&DEFAULT_POINTS).unwrap();
        for (level, expected) in [
            (0.0, 10),
            (15.0, 12),
            (17.6, 20),
            (20.0, 70),
            (25.0, 90),
            (27.0, 100),
            (255.0, 100),
        ] {
            assert_eq!(curve.target(level, 10, 100), Some(expected));
        }
    }

    #[test]
    fn supports_fractional_saved_points_and_rounds_ties_to_even() {
        let points = [(12.0, 0.0), (14.5, 5.0), (42.0, 100.0)];
        let curve = Curve::new(&points).unwrap();
        assert_eq!(curve.target(13.25, 0, 100), Some(2));
        assert_eq!(curve.target(14.5, 10, 80), Some(10));
        assert_eq!(curve.target(42.0, 10, 80), Some(80));
    }

    #[test]
    fn rejects_invalid_curves_limits_and_readings() {
        assert!(Curve::new(&[(12.0, 0.0), (12.0, 100.0)]).is_none());
        assert!(Curve::new(&[(12.0, 0.0), (f64::NAN, 100.0)]).is_none());
        assert!(Curve::new(&[(12.0, 0.0), (20.0, 90.0), (24.0, 80.0), (27.0, 100.0)]).is_none());
        let curve = Curve::new(&DEFAULT_POINTS).unwrap();
        assert_eq!(curve.target(f64::INFINITY, 10, 80), None);
        assert_eq!(curve.target(20.0, 80, 10), None);
        assert_eq!(curve.target(20.0, 0, 101), None);
    }
}
