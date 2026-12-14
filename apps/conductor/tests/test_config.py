"""What a conductor will start on, and what it refuses with a reason.

Every refusal here is checked for naming the setting that caused it.
A conductor is started by a service manager at a beamline, where the
only thing anybody sees is one line in a log, and a message saying the
configuration is wrong without saying which part sends whoever is on
shift to read this file.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

import pytest

from conductor.claims import Scope
from conductor.config import Beam, ConfigError, TomoscanServer, from_mapping, load

if TYPE_CHECKING:
    from pathlib import Path

COMPLETE = """
beamline = "2-bm"

[keeper]
base_url = "https://keeper.example/"
token = "a-conductor-token"
"""


def _settings() -> dict[str, Any]:
    """The least a configuration can carry, for a test that varies one table."""
    return {"beamline": "2-bm", "keeper": {"base_url": "https://keeper.example", "token": "t"}}


def test_a_complete_file_gives_the_three_things_a_conductor_needs(tmp_path: Path) -> None:
    path = tmp_path / "conductor.toml"
    path.write_text(COMPLETE, encoding="utf-8")

    config = load(path)

    assert config.beamline == "2-bm"
    assert config.base_url == "https://keeper.example"
    assert config.token == "a-conductor-token"


def test_a_trailing_slash_is_dropped_so_a_path_does_not_double_up() -> None:
    """Every caller of this appends a path that starts with one.

    A base URL kept as written would produce `//executions`, which some
    servers route and some do not, and the ones that do not answer 404
    to a conductor that looks correctly configured.
    """
    config = from_mapping(
        {"beamline": "2-bm", "keeper": {"base_url": "https://keeper.example/", "token": "t"}}
    )

    assert config.base_url == "https://keeper.example"


def test_settings_are_trimmed_so_a_stray_space_is_not_a_different_beamline() -> None:
    """The keeper compares a beamline as written, which makes whitespace load-bearing.

    A conductor configured with a trailing space would ask for work at a
    beamline that does not exist and would wait forever without ever
    reporting an error.
    """
    config = from_mapping(
        {"beamline": " 2-bm ", "keeper": {"base_url": "https://keeper.example", "token": " t "}}
    )

    assert config.beamline == "2-bm"
    assert config.token == "t"


@pytest.mark.parametrize(
    ("settings", "named"),
    [
        ({"keeper": {"base_url": "https://a.example", "token": "t"}}, "beamline"),
        ({"beamline": "  ", "keeper": {"base_url": "https://a.example", "token": "t"}}, "beamline"),
        ({"beamline": "2-bm"}, "keeper.base_url"),
        ({"beamline": "2-bm", "keeper": {"token": "t"}}, "keeper.base_url"),
        ({"beamline": "2-bm", "keeper": {"base_url": "https://a.example"}}, "keeper.token"),
        (
            {"beamline": "2-bm", "keeper": {"base_url": "https://a.example", "token": ""}},
            "keeper.token",
        ),
    ],
    ids=[
        "no-beamline",
        "blank-beamline",
        "no-keeper-table",
        "no-base-url",
        "no-token",
        "blank-token",
    ],
)
def test_a_missing_setting_is_refused_by_name(settings: dict[str, object], named: str) -> None:
    with pytest.raises(ConfigError) as problem:
        from_mapping(settings)

    assert named in str(problem.value)


def test_a_base_url_that_is_not_http_is_refused_before_anything_tries_it() -> None:
    """A host with no scheme is the likely typo, and it fails far from here.

    Left alone it becomes `keeper.example/executions`, which a client reads
    as a relative path, so the first symptom is a request to somewhere
    that was never configured.
    """
    with pytest.raises(ConfigError) as problem:
        from_mapping({"beamline": "2-bm", "keeper": {"base_url": "keeper.example", "token": "t"}})

    assert "http" in str(problem.value)


def test_a_file_that_is_not_toml_is_refused_naming_the_file(tmp_path: Path) -> None:
    path = tmp_path / "conductor.toml"
    path.write_text("beamline = 2-bm\n", encoding="utf-8")

    with pytest.raises(ConfigError) as problem:
        load(path)

    assert str(path) in str(problem.value)


def test_a_file_that_is_not_there_is_refused_naming_the_path(tmp_path: Path) -> None:
    """The commonest startup mistake, and the one worth the clearest message."""
    missing = tmp_path / "nowhere.toml"

    with pytest.raises(ConfigError) as problem:
        load(missing)

    assert str(missing) in str(problem.value)


def test_a_configuration_with_no_control_table_may_write_nothing() -> None:
    assert from_mapping(_settings()).writable == frozenset()


def test_a_control_table_naming_a_prefix_permits_everything_beneath_it() -> None:
    settings = _settings()
    settings["control"] = {"writable": ["corasim19bm:"]}

    writable = from_mapping(settings).writable

    assert writable == frozenset({Scope.namespace("corasim19bm:")})


def test_a_control_table_naming_a_record_permits_that_record_alone() -> None:
    settings = _settings()
    settings["control"] = {"writable": ["corasim19bm:m1"]}

    writable = from_mapping(settings).writable

    assert writable == frozenset({Scope.record("corasim19bm:m1")})


def test_a_control_table_that_is_not_a_table_is_refused() -> None:
    settings = _settings()
    settings["control"] = "corasim19bm:"

    with pytest.raises(ConfigError, match="control must be a table"):
        from_mapping(settings)


def test_a_control_table_that_names_nothing_writable_is_refused() -> None:
    settings = _settings()
    settings["control"] = {}

    with pytest.raises(ConfigError, match=r"control\.writable is required"):
        from_mapping(settings)


def test_a_control_table_whose_writable_list_is_empty_is_refused() -> None:
    settings = _settings()
    settings["control"] = {"writable": []}

    with pytest.raises(ConfigError, match="non-empty list"):
        from_mapping(settings)


def test_a_writable_entry_that_is_only_a_separator_is_refused_at_startup() -> None:
    settings = _settings()
    settings["control"] = {"writable": [":"]}

    with pytest.raises(ConfigError, match="not one"):
        from_mapping(settings)


def _a_token_file(tmp_path: Path, contents: str = "a-bearer-token", mode: int = 0o600) -> Path:
    path = tmp_path / "token"
    path.write_text(contents, encoding="utf-8")
    path.chmod(mode)
    return path


def test_a_token_file_is_read_so_the_configuration_is_not_itself_a_credential(
    tmp_path: Path,
) -> None:
    config = from_mapping(
        {
            "beamline": "2-bm",
            "keeper": {"base_url": "https://k.example", "token_file": str(_a_token_file(tmp_path))},
        }
    )
    assert config.token == "a-bearer-token"


def test_a_token_file_is_stripped_so_a_trailing_newline_is_not_part_of_the_credential(
    tmp_path: Path,
) -> None:
    config = from_mapping(
        {
            "beamline": "2-bm",
            "keeper": {
                "base_url": "https://k.example",
                "token_file": str(_a_token_file(tmp_path, "a-bearer-token\n")),
            },
        }
    )
    assert config.token == "a-bearer-token"


def test_naming_both_a_token_and_a_token_file_is_refused_rather_than_ranked(
    tmp_path: Path,
) -> None:
    """Both is an error and not a precedence rule.

    A precedence rule is how a deployment authenticates as something
    other than the file appears to say.
    """
    with pytest.raises(ConfigError, match="exactly"):
        from_mapping(
            {
                "beamline": "2-bm",
                "keeper": {
                    "base_url": "https://k.example",
                    "token": "inline",
                    "token_file": str(_a_token_file(tmp_path)),
                },
            }
        )


def test_a_token_file_readable_by_group_or_other_is_refused(tmp_path: Path) -> None:
    """The gain is that the configuration stops being a secret.

    That gain is only real if the file it points at is one, so a
    permissive mode is refused rather than warned about.
    """
    with pytest.raises(ConfigError, match="readable by"):
        from_mapping(
            {
                "beamline": "2-bm",
                "keeper": {
                    "base_url": "https://k.example",
                    "token_file": str(_a_token_file(tmp_path, mode=0o644)),
                },
            }
        )


def test_a_relative_token_file_is_refused_because_a_unit_has_its_own_directory(
    tmp_path: Path,
) -> None:
    with pytest.raises(ConfigError, match="relative"):
        from_mapping(
            {
                "beamline": "2-bm",
                "keeper": {"base_url": "https://k.example", "token_file": "etc/token"},
            }
        )


def test_a_token_file_that_is_not_there_is_refused_naming_it(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="cannot read"):
        from_mapping(
            {
                "beamline": "2-bm",
                "keeper": {"base_url": "https://k.example", "token_file": str(tmp_path / "absent")},
            }
        )


def test_an_empty_token_file_is_refused_rather_than_authenticating_as_nobody(
    tmp_path: Path,
) -> None:
    with pytest.raises(ConfigError, match="empty"):
        from_mapping(
            {
                "beamline": "2-bm",
                "keeper": {
                    "base_url": "https://k.example",
                    "token_file": str(_a_token_file(tmp_path, "")),
                },
            }
        )


def test_a_run_table_naming_no_scan_timeout_leaves_the_adapter_its_own() -> None:
    """None rather than a number, so this file holds no second copy of it.

    A default repeated here is a default that can drift from the one the
    adapter applies, and the two would disagree about how long a
    beamline waits without either being wrong on its own terms.
    """
    settings = _settings()
    settings["run"] = {"prefix": "2bmb:TomoScan:", "routines": ["tomography_scan"]}

    (engine,) = from_mapping(settings).engines

    assert isinstance(engine, TomoscanServer)
    assert engine.scan_timeout is None


def test_a_run_table_naming_a_scan_timeout_carries_it() -> None:
    """What a beamline whose scans outgrew the default writes.

    Measured at 19-BM on 20261104: a 1205GB scan finished 59 minutes and
    42 seconds after the one before it, against a bound of 60. A station
    that knows its own longest scan should not be inheriting that.
    """
    settings = _settings()
    settings["run"] = {
        "prefix": "2bmb:TomoScan:",
        "routines": ["tomography_scan"],
        "scan_timeout": 28800,
    }

    (engine,) = from_mapping(settings).engines

    assert isinstance(engine, TomoscanServer)
    assert engine.scan_timeout == 28800.0


def test_a_run_table_naming_no_places_gives_an_engine_that_places_nothing() -> None:
    settings = _settings()
    settings["run"] = {"prefix": "19bm:TomoScan:", "routines": ["collect"]}

    (engine,) = from_mapping(settings).engines

    assert isinstance(engine, TomoscanServer)
    assert engine.places == {}


def test_a_run_table_naming_places_carries_each_one_and_its_folder() -> None:
    settings = _settings()
    settings["run"] = {
        "prefix": "19bm:TomoScan:",
        "routines": ["collect"],
        "places": {"19-bm": "/data/cora/", "workstation": "/scratch/cora"},
    }

    (engine,) = from_mapping(settings).engines

    assert isinstance(engine, TomoscanServer)
    assert engine.places == {"19-bm": "/data/cora/", "workstation": "/scratch/cora"}


@pytest.mark.parametrize(
    ("places", "complaint"),
    [
        ("19-bm=/data/cora/", "must be a table"),
        ({"19_BM": "/data/cora/"}, "lower case, digits and hyphens"),
        ({"19-bm": "data/cora/"}, "absolute folder"),
        ({"19-bm": 7}, "absolute folder"),
    ],
)
def test_a_places_table_that_cannot_be_used_is_refused_at_load(
    places: object, complaint: str
) -> None:
    settings = _settings()
    settings["run"] = {"prefix": "19bm:TomoScan:", "routines": ["collect"], "places": places}

    with pytest.raises(ConfigError, match=complaint):
        from_mapping(settings)


def test_a_run_table_naming_no_station_leaves_the_engine_to_read_one_off_the_prefix() -> None:
    settings = _settings()
    settings["run"] = {"prefix": "19bm:TomoScan:", "routines": ["collect"]}

    (engine,) = from_mapping(settings).engines

    assert isinstance(engine, TomoscanServer)
    assert engine.station == ()


def test_a_run_table_naming_a_station_carries_each_namespace_in_order() -> None:
    """What 19-BM writes: its server's namespace, and the two its motors are under."""
    settings = _settings()
    settings["run"] = {
        "prefix": "19bm:TomoScan:",
        "routines": ["collect"],
        "station": ["19bm:", " 19bmSoft:", "19bmHXP:"],
    }

    (engine,) = from_mapping(settings).engines

    assert isinstance(engine, TomoscanServer)
    assert engine.station == ("19bm:", "19bmSoft:", "19bmHXP:")


@pytest.mark.parametrize(
    ("prefix", "station"),
    [
        ("corasim19bm:TomoScan:", ["19bm:", "19bmSoft:", "19bmHXP:"]),
        ("19bm:TomoScan:", ["corasim19bm:"]),
        ("19bm:TomoScan:", ["19bmSoft:", "19bmHXP:"]),
    ],
    ids=["repointed-to-the-simulator", "repointed-to-the-station", "server-left-out"],
)
def test_a_station_that_does_not_hold_the_prefix_is_refused_at_load(
    prefix: str, station: list[str]
) -> None:
    """The repoint the station check exists for, made with the list left behind.

    A conductor moved between its simulator and the station without its
    list would compare claims with the place it no longer drives, which
    is the drift a station of one namespace could never fall into.
    Refusing to start is what keeps a list from being that second thing
    to forget.
    """
    settings = _settings()
    settings["run"] = {"prefix": prefix, "routines": ["collect"], "station": station}

    with pytest.raises(ConfigError, match=r"run\.station .* none of them holds run\.prefix"):
        from_mapping(settings)


@pytest.mark.parametrize(
    ("station", "complaint"),
    [
        ("19bm:", "must be a list"),
        ([], "non-empty list of namespaces"),
        (["19bm"], "each ending in ':'"),
        ([":"], "each ending in ':'"),
        (["19bm:", 7], "each ending in ':'"),
    ],
    ids=["a-string", "empty", "a-bare-word", "only-a-separator", "not-a-string"],
)
def test_a_station_that_cannot_be_used_is_refused_at_load(station: object, complaint: str) -> None:
    """A bare word would cover by spelling, so `19bm` would hold `19bmSoft:` and more."""
    settings = _settings()
    settings["run"] = {"prefix": "19bm:TomoScan:", "routines": ["collect"], "station": station}

    with pytest.raises(ConfigError, match=complaint):
        from_mapping(settings)


def test_a_station_on_a_profile_table_is_refused_rather_than_ignored() -> None:
    """Read and dropped, it would say claims there are compared when nothing compares them."""
    settings = _settings()
    settings["run"] = {
        "profile": "beamline.startup:run",
        "routines": ["flyscan"],
        "station": ["19bm:"],
    }

    with pytest.raises(ConfigError, match=r"run\.station .* names a profile"):
        from_mapping(settings)


def test_a_scan_timeout_that_is_not_a_number_is_refused_at_load() -> None:
    settings = _settings()
    settings["run"] = {
        "prefix": "2bmb:TomoScan:",
        "routines": ["tomography_scan"],
        "scan_timeout": "an hour",
    }

    with pytest.raises(ConfigError, match="must be a number of seconds"):
        from_mapping(settings)


def test_a_scan_timeout_of_zero_is_refused_rather_than_read_as_no_bound() -> None:
    """Nothing is a plausible reading of zero and both are dangerous.

    Read as no bound it waits forever; read as expire-at-once it stops
    waiting before the server has picked the scan up. Refusing says so
    at startup instead.
    """
    settings = _settings()
    settings["run"] = {
        "prefix": "2bmb:TomoScan:",
        "routines": ["tomography_scan"],
        "scan_timeout": 0,
    }

    with pytest.raises(ConfigError, match="greater than zero"):
        from_mapping(settings)


def _beam_settings(beam: object) -> dict[str, object]:
    settings = _settings()
    settings["run"] = {"prefix": "19bm:TomoScan:", "routines": ["collect"], "beam": beam}
    return settings


def test_a_run_table_naming_no_beam_starts_scans_without_asking() -> None:
    settings = _settings()
    settings["run"] = {"prefix": "19bm:TomoScan:", "routines": ["collect"]}

    (engine,) = from_mapping(settings).engines

    assert isinstance(engine, TomoscanServer)
    assert engine.beam is None


def test_a_run_table_naming_a_beam_carries_its_record_and_floor() -> None:
    (engine,) = from_mapping(_beam_settings({"record": "ring:current", "floor": 10})).engines

    assert isinstance(engine, TomoscanServer)
    assert engine.beam == Beam(record="ring:current", floor=10.0)


@pytest.mark.parametrize(
    ("beam", "said"),
    [
        ("ring:current", r"run\.beam must be a table"),
        ({"floor": 10}, r"run\.beam\.record must name a record"),
        ({"record": " ", "floor": 10}, r"run\.beam\.record must name a record"),
        ({"record": "ring:current"}, r"run\.beam\.floor must be a number"),
        ({"record": "ring:current", "floor": True}, r"run\.beam\.floor must be a number"),
        ({"record": "ring:current", "floor": 0}, "greater than zero"),
        ({"record": "ring:current", "floor": 10, "least": 5}, r"takes only record and floor"),
    ],
    ids=[
        "not-a-table",
        "no-record",
        "blank-record",
        "no-floor",
        "a-boolean",
        "zero",
        "a-stray-key",
    ],
)
def test_a_beam_table_that_cannot_be_watched_is_refused_at_load(beam: object, said: str) -> None:
    with pytest.raises(ConfigError, match=said):
        from_mapping(_beam_settings(beam))
