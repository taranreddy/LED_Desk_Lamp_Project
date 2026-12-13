"""Simulated PID-controlled finish-curing oven for the wooden table line."""

from __future__ import annotations

import random
from dataclasses import dataclass

CURING_SETPOINT_C = 56.0
CURING_MIN_C = 49.0
COOLING_RATE_C_PER_SECOND = 0.25
HEATER_GAIN_C_PER_SECOND = 0.35
PID_KP = 10.0
PID_KI = 2.0
PID_KD = 0.5


class PIDController:
    """Discrete PID controller with a clamped integral term."""

    def __init__(
        self,
        kp: float,
        ki: float,
        kd: float,
        setpoint: float,
        initial_integral: float = 0.0,
    ):
        self.kp = kp
        self.ki = ki
        self.kd = kd
        self.setpoint = setpoint
        self._integral = initial_integral
        self._previous_error = 0.0

    def compute(self, measured: float, dt: float) -> float:
        error = self.setpoint - measured
        self._integral = max(-100.0, min(100.0, self._integral + error * dt))
        derivative = (error - self._previous_error) / dt if dt > 0 else 0.0
        self._previous_error = error
        output = self.kp * error + self.ki * self._integral + self.kd * derivative
        return max(0.0, min(100.0, output))


@dataclass(frozen=True)
class OvenReading:
    temperature_c: float
    heater_output_pct: float
    heater_enabled: bool
    fault: bool


class FinishCuringOven:
    """Advance the simulated curing oven by one control interval."""

    _STEADY_STATE_OUTPUT = (
        COOLING_RATE_C_PER_SECOND / HEATER_GAIN_C_PER_SECOND * 100.0
    )

    def __init__(self):
        self.temperature_c = CURING_SETPOINT_C
        self._pid = PIDController(
            PID_KP,
            PID_KI,
            PID_KD,
            CURING_SETPOINT_C,
            initial_integral=self._STEADY_STATE_OUTPUT / PID_KI,
        )
        self.fault = False

    def step(self, heater_enabled: bool, dt: float = 1.0) -> OvenReading:
        if dt <= 0:
            raise ValueError("Control interval must be greater than zero.")
        output = self._pid.compute(self.temperature_c, dt)
        heater_gain = HEATER_GAIN_C_PER_SECOND if heater_enabled else 0.0
        change = (
            -COOLING_RATE_C_PER_SECOND
            + heater_gain * (output / 100.0)
            + random.uniform(-0.05, 0.05)
        )
        self.temperature_c = max(-10.0, self.temperature_c + change * dt)
        self.fault = self.temperature_c < CURING_MIN_C
        return OvenReading(
            temperature_c=self.temperature_c,
            heater_output_pct=output if heater_enabled else 0.0,
            heater_enabled=heater_enabled,
            fault=self.fault,
        )
