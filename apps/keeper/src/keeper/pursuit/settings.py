"""What a deployment configures about pursuits, read once when the context is wired.

Pursuit's own settings rather than fields on the chassis, which is the rule
the chassis settings state: a value one context reads belongs to that
context, so a test that never starts a pursuit never has to know about it.

## The ceiling on a relayed pursuit

RELAYED_PURSUIT_CEILING is a JSON object keyed by budget dimension, such
as `{"Executions": 20, "ComputeSeconds": 7200}`. A pursuit a relay starts
has to bound every dimension the ceiling names, each at or under it.

Every dimension the ceiling names, and not just those the pursuit happens
to name, because a dimension a budget leaves out is unbounded on that axis.
A ceiling on compute seconds that a budget could escape by not mentioning
compute seconds would be no ceiling.

Empty by default, and empty refuses every relayed pursuit. A deployment
that has not said how far a relay may go has not let one go anywhere,
which is the direction a missing setting should fail. A deployment that
wants no relay leaves it unset; one that wants relays says how far.

Read here and checked here, so a dimension misspelt in the setting stops
the process at boot rather than surfacing as a refusal the first time an
operator approves something.
"""

from collections.abc import Mapping
from types import MappingProxyType

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from keeper.pursuit.aggregates.pursuit import BudgetDimension


class PursuitSettings(BaseSettings):
    """The pursuit context's configuration, from environment variables and `.env`."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    relayed_pursuit_ceiling: dict[BudgetDimension, int] = {}

    @field_validator("relayed_pursuit_ceiling")
    @classmethod
    def _every_limit_is_positive(
        cls, value: dict[BudgetDimension, int]
    ) -> dict[BudgetDimension, int]:
        """Refuse a limit nothing could satisfy, at boot rather than at the first request."""
        for dimension, limit in value.items():
            if limit <= 0:
                raise ValueError(f"RELAYED_PURSUIT_CEILING gives {dimension} a limit of {limit}")
        return value

    @property
    def ceiling(self) -> Mapping[BudgetDimension, int]:
        """The ceiling, read-only, so no handler can widen it in place."""
        return MappingProxyType(dict(self.relayed_pursuit_ceiling))


__all__ = ["PursuitSettings"]
