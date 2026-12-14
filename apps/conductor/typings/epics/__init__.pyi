"""The handful of pyepics calls this project makes, and no more.

pyepics ships neither stubs nor a `py.typed`, so under strict checking
every value that crosses it is unknown and the checking stops at the
boundary. This is that boundary, written narrow on purpose: a list of what
this project depends on rather than a copy of what pyepics offers.

Hand written, and pyright takes it on trust. Nothing here is checked
against the installed package by the type checker, which is what
`test_the_epics_stub_describes_the_package_it_stands_in_for` is for: it
exercises each of these against a live soft IOC and asserts they behave as
declared, so a release that moved a signature fails a test rather than
quietly teaching pyright something untrue.

Two return types are deliberately loose. `PV.get` really does return
whatever the record holds, which is why `EpicsControl` narrows it before
arithmetic. `PV.put` returns 1 on success and None on timeout, which is
why the adapter tests for None rather than for falsehood: a successful put
of the value 0 must not read as a failure.

A monitor callback is `Callable[..., None]` rather than a written out
signature. pyepics calls it with keywords and chooses which ones from
what the channel carries, so a caller takes the two or three it wants
and `**kw` for the rest. Spelling that as a protocol would describe a
call pyepics does not make.
"""

from collections.abc import Callable
from ctypes import c_long
from typing import Any

from . import ca as ca

class PV:
    type: str
    """The DBR type the server answers with, such as `time_char`.

    Read rather than set. It is how a character waveform is told apart
    from a native string, which matters because the second silently
    holds forty characters and a beamline file path does not fit.
    """

    count: int
    """How many elements the channel last heard of, which is 1 for a scalar.

    The record's size until the first monitor update arrives, and after
    it the length of whatever value arrived last, because pyepics
    overwrites this with every update: a text record holding a blank says
    1 here. A get given no count of its own asks for this many, even one
    that skips the cache.
    """

    nelm: int
    """How many elements the record has room for, as the server declared it.

    What a size is read from when it has to be the record's own rather
    than its latest value's.
    """

    pvname: str

    chid: c_long
    """The library's handle for the channel, set as the channel is made.

    A channel holds one before anything has answered, which is what
    lets an unresolved channel be cleared and not only a connected
    one. Carried here because clearing needs it and `disconnect` does
    not do it.
    """

    def __init__(
        self,
        pvname: str,
        /,
        *,
        callback: Callable[..., None] | None = ...,
        connection_timeout: float | None = ...,
    ) -> None: ...
    def wait_for_connection(self, timeout: float | None = ...) -> bool: ...
    def get(
        self,
        *,
        count: int | None = ...,
        as_string: bool = ...,
        timeout: float | None = ...,
        use_monitor: bool = ...,
    ) -> Any: ...
    def put(
        self,
        value: Any,
        /,
        *,
        wait: bool = ...,
        timeout: float = ...,
    ) -> int | None: ...
    def get_ctrlvars(self, *, timeout: float = ...) -> dict[str, Any] | None:
        """What the record publishes about the values it takes.

        `lower_ctrl_limit` and `upper_ctrl_limit` for a number, both zero
        when the record sets none, and `enum_strs` for a choice. None when
        the server did not answer in time.
        """
    def add_callback(self, callback: Callable[..., None], /) -> int:
        """Hear every update the channel's own subscription delivers, until removed.

        The number returned is what removes it again.
        """
    def remove_callback(self, index: int, /) -> None: ...
    def clear_auto_monitor(self) -> None:
        """Drop the subscription a channel takes out for itself as it connects."""
    def disconnect(self) -> None: ...

def caput(
    pvname: str,
    value: Any,
    /,
    *,
    wait: bool = ...,
    timeout: float = ...,
) -> int | None: ...
def caget(
    pvname: str,
    /,
    *,
    as_string: bool = ...,
    timeout: float = ...,
) -> Any: ...
def camonitor(
    pvname: str,
    /,
    *,
    callback: Callable[..., None] = ...,
    connection_timeout: float = ...,
) -> None: ...
def camonitor_clear(pvname: str, /) -> None: ...
