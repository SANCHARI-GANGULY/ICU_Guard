"""Transparent prototype scoring of recorded dataset vital summaries.

These are user-brief demonstration thresholds, not NEWS2 or a validated protocol.
No timestamps or temporal features are manufactured from the cross-sectional file.
"""
import hashlib
import json
from pydantic import BaseModel, ConfigDict, Field, model_validator


class RuleConfig(BaseModel):
    model_config = ConfigDict(extra='forbid', allow_inf_nan=False)
    heart_rate_low: float = Field(50, ge=0, le=300)
    heart_rate_high: float = Field(100, ge=0, le=300)
    spo2_low: float = Field(92, ge=0, le=100)
    respiratory_rate_low: float = Field(8, ge=0, le=100)
    respiratory_rate_high: float = Field(24, ge=0, le=100)
    systolic_bp_low: float = Field(90, ge=0, le=300)
    temperature_low: float = Field(35.5, ge=25, le=45)
    temperature_high: float = Field(38.5, ge=25, le=45)
    medium_score: int = Field(3, ge=1, le=7)
    high_score: int = Field(6, ge=2, le=8)

    @model_validator(mode='after')
    def ordered_bounds(self):
        if self.heart_rate_low >= self.heart_rate_high or self.respiratory_rate_low >= self.respiratory_rate_high or self.temperature_low >= self.temperature_high or self.medium_score >= self.high_score:
            raise ValueError('Lower bounds must be below upper bounds; medium score must be below high score')
        return self


def version(config):
    return hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()[:12]


def assess(record, config):
    checks = [
        ('heart_rate_mean', 'Heart rate', 'bpm', config['heart_rate_low'], config['heart_rate_high'], 1),
        ('spo2_mean', 'SpO₂', '%', config['spo2_low'], None, 2),
        ('respiratory_rate_mean', 'Respiratory rate', '/min', config['respiratory_rate_low'], config['respiratory_rate_high'], 1),
        ('systolic_bp_mean', 'Systolic BP', 'mmHg', config['systolic_bp_low'], None, 2),
        ('temperature_mean', 'Temperature', '°C', config['temperature_low'], config['temperature_high'], 2),
    ]
    score, flags, missing = 0, [], []
    for field, name, unit, lower, upper, weight in checks:
        value = record.get(field)
        if value is None:
            missing.append(field)
            continue
        direction = 'below' if lower is not None and value < lower else 'above' if upper is not None and value > upper else None
        if direction:
            cutoff = lower if direction == 'below' else upper
            score += weight
            flags.append(dict(field=field, label=name, value=value, unit=unit, points=weight,
                              reason=f'{name} {value:g} {unit} is {direction} configured {cutoff:g} {unit}'))
    level = 'high' if score >= config['high_score'] else 'moderate' if score >= config['medium_score'] else 'low'
    if missing and score < config['medium_score']:
        level = 'incomplete'
    return dict(score=score, maximum=8, level=level, flags=flags, missing_fields=missing,
                complete=not missing, rules_version=version(config), source='Recorded dataset summaries',
                assessment_type='Prototype rule score; not a mortality probability', temporal_data=False)
