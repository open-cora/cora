#!/usr/bin/env bash
# Installs one reporter process as a `systemd --user` service, with no root
# and no system package.
#
#   BEAMLINE=2-bm PREFIX=corasim2bmb:TomoScan: ./install.sh
#   BEAMLINE=19-bm INSTANCE=scans WATCH=tomoscan SCAN_PREFIX=19bm:TomoScan: ./install.sh
#   BEAMLINE=19-bm INSTANCE=offsite WATCH="globus-transfer globus-compute" ARRIVALS=1 ./install.sh
#
# Re-running it is how a new revision is deployed. It restarts the service
# it installs rather than relying on `enable --now`, which is a no-op
# against something already running and would leave a changed unit on disk
# that never reaches the process. It restarts nothing else, because a feed
# restarted while a scan runs says nothing further about that scan.
#
# ## Two kinds of process, one per install
#
# PREFIX installs a feed: the reporter reads one engine's records as they
# change, so it runs where those records answer, and what it misses while
# it is down is gone for good. WATCH installs a poller: it asks the
# services holding handed-off work how that work turned out, so it runs
# where those services answer, and it catches up when it comes back.
#
# Both are `python -m reporter`, and one install is one of them. They are
# one program because they write the same account to the same keeper as
# the same principal, and two processes because they fail differently:
# nothing a poller does should be able to take a feed down with it. So an
# install naming both is refused rather than read as two services.
#
# WATCH is space separated, from globus-transfer, globus-compute,
# tomoscan and iri. Asking a scan server needs Channel Access to a beamline subnet
# and asking Globus or a facility's IRI API needs egress to the internet, and at this facility no
# host has both, so a deployment that hands off both kinds of work runs a
# poller for each, and each leaves alone what it does not recognise.
#
# ARRIVALS=1 also records, in custody, where each finished collect's scan
# landed, the dataset each finished process wrote and where each finished
# move's data arrived. It is off by default because it writes to custody,
# which the keeper has to grant this principal first. PAUSE is whole
# seconds between passes. SCAN_PREFIX is the scan server a tomoscan poller
# must reach: it is checked here and not
# given to the service, which reads the prefix out of each reference
# instead. All three shape a poller, so a feed install refuses them.
#
# ## Instances
#
# INSTANCE renames the unit from cora-reporter.service to
# cora-reporter-INSTANCE.service, and a host running two processes needs
# it. A unit directory here is one NFS directory mounted by every machine
# in the account, so two installs under one name are not two services: the
# second overwrites the first, and because ConditionHost is written from
# the hostname, it also stops the first from ever starting again. So a unit
# of the same name pinned to another host is refused rather than replaced.
#
# ## What it does not do
#
# It does not write the configuration, because that file holds the
# beamline's bearer token. Minting and distributing those belongs to
# whoever runs the keeper, and a token that this script could create is a
# token this script could create for any beamline. A poller reuses the
# beamline's configuration by default, because both kinds of process speak
# to the keeper as the same principal, and one with no BEAMLINE is pointed
# at its own with CONFIG.
#
# It does not install dependencies unless SYNC=1 asks, which needs a
# package index. A beamline whose host cannot reach one builds the
# virtualenv on a machine that can and shares it, which is what the shared
# home is for.
#
# ## One virtualenv for every reporter in the account
#
# The package declares no core dependencies on purpose, so every process is
# a set of extras: `service` for the HTTP client always, `epics` to read
# records, `watch` to ask Globus, and `describe-hdf5` where a configuration
# sets `dataset.describer`. The virtualenv sits beside the code in the
# shared home, so every reporter in the account runs from it, and a sync is
# exact: syncing one process's extras would remove every other's. So
# SYNC=1 reads each reporter unit in the account that runs from this
# virtualenv, and the configuration it names, and installs what all of
# them need. EXTRAS adds to that rather than replacing it.
#
# ## Why it reads what the process will read before starting it
#
# A reporter that cannot see what it is meant to watch is not an error
# anybody notices. A feed starts, polls a record that never answers,
# reports nothing, and looks exactly like a beamline where nothing has run.
# A poller fails every pass while looking like a facility with nothing
# outstanding. So whatever this one will read is asked first, and silence
# stops the install.
#
# The two keeper ids are read as well as the scan records, because they
# are the pair that says which step a scan belonged to. A feed without
# them still runs and ignores every scan for looking hand-started, and a
# tomoscan poller without them cannot tell its scan from the next one,
# which is the same silence by a different route.
#
# Records are read through the virtualenv's own pyepics, under the EPICS
# environment the unit is about to be given. This used to be caget, which
# is a separate EPICS install a beamline account may not have on its PATH,
# and that is what it turned out to be on the first host this ever ran on.
# Asking the library the service uses, addressed the way the service will
# be addressed, is both one fewer thing to install and the only version of
# this question whose answer is about the service rather than about a
# shell.

set -euo pipefail

BEAMLINE="${BEAMLINE:-}"
PREFIX="${PREFIX:-}"
WATCH="${WATCH:-}"
INSTANCE="${INSTANCE:-}"
ARRIVALS="${ARRIVALS:-}"
PAUSE="${PAUSE:-}"
SCAN_PREFIX="${SCAN_PREFIX:-}"

KNOWN_FAR_SIDES="globus-transfer globus-compute tomoscan iri"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/../.." && pwd)"
PYTHON="${APP_DIR}/.venv/bin/python3"

ETC="${ETC:-${HOME}/.config/cora}"
CA_BUNDLE="${CA_BUNDLE:-${ETC}/ca-bundle.crt}"
EPICS_ENV="${EPICS_ENV:-${ETC}/epics.env}"
IRI_ENV="${IRI_ENV:-${ETC}/iri.env}"

UNIT_DIR="${HOME}/.config/systemd/user"
DEPLOY_HOST="$(hostname)"

say() { printf '  %s\n' "$*"; }
die() { printf 'refused: %s\n' "$*" >&2; exit 1; }

# Which kind of process, decided from what was asked for rather than from
# a guess, and before anything is read or written.
if [ -n "${PREFIX}" ] && [ -n "${WATCH}" ]; then
    die "PREFIX installs a feed and WATCH installs a poller, and one install is
    one process. A host that needs both runs this twice, and gives the second
    its own INSTANCE."
fi
if [ -n "${PREFIX}" ]; then
    PROFILE=feed
elif [ -n "${WATCH}" ]; then
    PROFILE=poller
else
    die "PREFIX or WATCH is required. PREFIX is the record prefix of the engine a
    feed reads, for example PREFIX=corasim2bmb:TomoScan:, and WATCH names the
    services a poller asks, from: ${KNOWN_FAR_SIDES}."
fi

case "${INSTANCE}" in
    *[!A-Za-z0-9-]*) die "INSTANCE is ${INSTANCE}, and it becomes part of a unit name, so it is letters, digits and dashes" ;;
esac
# Spelled out rather than built, so that one grep for a unit name seen on a
# host finds this script. The second line is what an instance renames it to.
UNIT="cora-reporter.service"
[ -n "${INSTANCE}" ] && UNIT="cora-reporter-${INSTANCE}.service"

# What the process is told to read, and what the checks below must ask
# about, which follow from the profile and nothing else. A poller asking
# only about scans has no use for a Globus credential, and refusing to
# install without one would refuse the only poller a beamline host can run.
asks_globus=no
asks_iri=no
asks_scans=no
SOURCE=""
ASKING=""
if [ "${PROFILE}" = feed ]; then
    [ -n "${BEAMLINE}" ] || die "a feed belongs to a beamline, so BEAMLINE is required, for example BEAMLINE=2-bm"
    for setting in ARRIVALS PAUSE SCAN_PREFIX; do
        [ -z "${!setting}" ] || die "${setting} shapes a poller, and PREFIX installs a feed"
    done
    SOURCE="--records ${PREFIX}"
    ROLE="at ${BEAMLINE}, reading ${PREFIX}"
    RESTART_SECONDS=15
else
    for far_side in ${WATCH}; do
        case " ${KNOWN_FAR_SIDES} " in
            *" ${far_side} "*) ;;
            *) die "${far_side} is not a service this asks. Pick from: ${KNOWN_FAR_SIDES}" ;;
        esac
        case "${far_side}" in
            globus-*) asks_globus=yes ;;
            tomoscan) asks_scans=yes ;;
            iri) asks_iri=yes ;;
        esac
        SOURCE="${SOURCE} --watch ${far_side}"
        ASKING="${ASKING:+${ASKING} }${far_side}"
    done
    [ -n "${ASKING}" ] || die "WATCH named nothing"
    case "${ARRIVALS:-0}" in
        1) SOURCE="${SOURCE} --arrivals" ;;
        0) ;;
        *) die "ARRIVALS is 1 or 0, not ${ARRIVALS}" ;;
    esac
    if [ -n "${BEAMLINE}" ]; then
        SOURCE="${SOURCE} --beamline ${BEAMLINE}"
    fi
    if [ -n "${PAUSE}" ]; then
        case "${PAUSE}" in
            *[!0-9]* | 0*) die "PAUSE is whole seconds between passes and more than none, not ${PAUSE}" ;;
        esac
        SOURCE="${SOURCE} --pause ${PAUSE}"
    fi
    if [ "${asks_scans}" = yes ]; then
        [ -n "${SCAN_PREFIX}" ] || die "WATCH names tomoscan, so SCAN_PREFIX is required: it is the
    scan server this host must be able to reach, for example
    SCAN_PREFIX=19bm:TomoScan:. It is checked here and not used by the
    service, which reads the prefix out of each reference instead."
    else
        [ -z "${SCAN_PREFIX}" ] || die "SCAN_PREFIX is the scan server a tomoscan poller checks, and WATCH does not name tomoscan"
    fi
    SOURCE="${SOURCE# }"
    ROLE="for ${BEAMLINE:-every beamline}, asking ${ASKING}"
    RESTART_SECONDS=30
fi

# The beamline's own, because both kinds of process reach one keeper as one
# principal. A poller that accounts for every beamline has no file of that
# name, so it is told which.
if [ -n "${BEAMLINE}" ]; then
    CONFIG="${CONFIG:-${ETC}/reporter-${BEAMLINE}.toml}"
fi
[ -n "${CONFIG:-}" ] || die "CONFIG is required when no BEAMLINE is given, because there is no per-beamline file to guess"

echo "Installing ${UNIT} on ${DEPLOY_HOST}"
say "app         ${APP_DIR}"
if [ "${PROFILE}" = feed ]; then
    say "a feed      ${ROLE}"
else
    say "a poller    ${ROLE}"
fi
say "config      ${CONFIG}"
echo

echo "Preflight"
# Before anything is written, because the account has one unit directory
# for every host. A unit of this name pinned somewhere else is that host's
# process, and writing this one over it would stop that one the next time
# its manager read the directory, with nothing on either host saying why.
if [ -f "${UNIT_DIR}/${UNIT}" ]; then
    pinned="$(sed -n 's/^ConditionHost=//p' "${UNIT_DIR}/${UNIT}" | head -n 1)"
    if [ -n "${pinned}" ] && [ "${pinned}" != "${DEPLOY_HOST}" ]; then
        die "${UNIT} is already pinned to ${pinned}, and installing it here would take
    it off there. Give this one its own INSTANCE, or retire that one on
    ${pinned} first."
    fi
fi

systemctl --user show-environment >/dev/null 2>&1 \
    || die "no systemd --user manager is running for this account"
linger="$(loginctl show-user "$(whoami)" -p Linger --value 2>/dev/null || echo no)"
[ "${linger}" = "yes" ] \
    || die "lingering is off, so this would stop at logout. Try: loginctl enable-linger $(whoami)"

# Before anything is written, because a host that cannot run the job armed
# at the end reboots into a reporter that never comes back, and that looks
# exactly like a beamline where nothing ran.
"${SCRIPT_DIR}/after-boot.sh" check || exit 1
say "cron        can bring this unit back after a reboot"

[ -r "${CONFIG}" ] || die "no configuration at ${CONFIG}. This script will not write
    it: the file holds a bearer token, and a script that could mint one for
    this caller could mint one for any."

mode="$(stat -c '%a' "${CONFIG}" 2>/dev/null || stat -f '%A' "${CONFIG}")"
[ "${mode}" = "600" ] || die "${CONFIG} is mode ${mode} and holds a token. chmod 600 it."
say "config      mode ${mode}"

[ -r "${CA_BUNDLE}" ] || die "no CA bundle at ${CA_BUNDLE}. The keeper presents a
    certificate from a private CA, so this needs a bundle carrying the system
    anchors plus that one."

# The extras one reporter process imports, read from the arguments its unit
# runs it with and from the configuration those arguments name.
extras_for() {
    local arguments=" $1 " configuration="$2" extras="service"
    case "${arguments}" in
        *" --records "* | *" --watch tomoscan "*) extras="${extras} epics" ;;
    esac
    case "${arguments}" in
        *" --subscribe "*) extras="${extras} subscribe" ;;
    esac
    case "${arguments}" in
        *" --watch globus-"* | *" --watch iri "*) extras="${extras} watch" ;;
    esac
    if grep -q '^[[:space:]]*describer[[:space:]]*=' "${configuration}"; then
        extras="${extras} describe-hdf5"
    fi
    printf '%s\n' "${extras}"
}

if [ "${SYNC:-0}" = "1" ]; then
    command -v uv >/dev/null || die "SYNC=1 needs uv on PATH"
    wanted="$(extras_for "${SOURCE}" "${CONFIG}")"
    # Whether a unit runs from this copy is asked of the directories rather
    # than read off the spelling. One home can be reached by two paths, a
    # link and what it points at, and a unit names the copy by whichever
    # its install was run through. Measured at a beamline: the feed's unit
    # spelled the copy one way and this script the other, so a comparison of
    # strings found no sibling, and the exact sync would have removed the
    # feed's libraries.
    own_copy="$(cd "${APP_DIR}" && pwd -P)"
    for sibling in "${UNIT_DIR}"/cora-reporter.service "${UNIT_DIR}"/cora-reporter-*.service; do
        [ -f "${sibling}" ] || continue
        [ "${sibling##*/}" != "${UNIT}" ] || continue
        command="$(sed -n 's/^ExecStart=//p' "${sibling}" | head -n 1)"
        interpreter="${command%% *}"
        case "${interpreter}" in
            */.venv/bin/python3) ;;
            *) continue ;;
        esac
        case "${command}" in
            "${interpreter} -m reporter "*) ;;
            *) continue ;;
        esac
        # A unit naming another copy, or one that is gone, shares nothing.
        copy="$(cd "${interpreter%/.venv/bin/python3}" 2>/dev/null && pwd -P)" || continue
        [ "${copy}" = "${own_copy}" ] || continue
        arguments="${command#"${interpreter} -m reporter "}"
        configuration="$(printf '%s\n' "${arguments}" | sed -n 's/^--config \([^ ]*\).*/\1/p')"
        [ -r "${configuration}" ] || die "${sibling##*/} runs from this virtualenv with ${configuration:-no configuration},
    which cannot be read here. A sync from here cannot tell which libraries
    it needs, and an exact sync would remove the ones it uses. Sync from a
    host that can read it."
        wanted="${wanted} $(extras_for "${arguments}" "${configuration}")"
        say "keeping     what ${sibling##*/} imports"
    done
    extras=""
    # Unquoted on purpose: a list of names, one per word.
    # shellcheck disable=SC2086
    for extra in $(printf '%s\n' ${wanted} | sort -u); do
        extras="${extras} --extra ${extra}"
    done
    say "syncing    ${extras}${EXTRAS:+ ${EXTRAS}}"
    # Unquoted on purpose: these are several arguments rather than one.
    # shellcheck disable=SC2086
    (cd "${APP_DIR}" && uv sync --locked --no-dev ${extras} ${EXTRAS:-})
fi
[ -x "${PYTHON}" ] || die "no virtualenv at ${APP_DIR}/.venv.
    Run again with SYNC=1, or share one built on a machine that can reach a
    package index."

"${PYTHON}" -c "import httpx" 2>/dev/null \
    || die "the virtualenv cannot import httpx, which every reporter needs to reach
    the keeper. Re-sync with SYNC=1."
reads_records=no
if [ "${PROFILE}" = feed ] || [ "${asks_scans}" = yes ]; then
    reads_records=yes
    # `epics.PV` rather than `import epics`, and this is not fussiness. A
    # beamline account commonly has a directory called `epics` in its home,
    # which Python imports as an empty namespace package, so the bare import
    # succeeds while pyepics is absent. Measured on the 2-BM host, where
    # `-P` does not help either. Touching a name pyepics actually defines is
    # what tells the two apart.
    "${PYTHON}" -c "import epics; epics.PV" 2>/dev/null \
        || die "the virtualenv has no usable pyepics, so this cannot read records.
    Re-sync with SYNC=1, or install it from wheels. Note that a bare
    'import epics' can succeed here against a directory of that name in the
    home, which is why this checks for a name pyepics defines."
fi
if [ "${asks_globus}" = yes ]; then
    "${PYTHON}" -c "import globus_sdk, globus_compute_sdk, alcf_tokens" 2>/dev/null \
        || die "the virtualenv cannot import the Globus SDKs and the token store, which
    asking Globus needs. Re-sync with SYNC=1."
fi
say "libraries   every one this process imports is there"

# The credential, before the service is started rather than at its first
# pass. A token store that is absent or belongs to nobody makes a poller
# that starts, fails every pass, and is restarted forever while looking
# like a facility with nothing outstanding.
if [ "${asks_globus}" = yes ]; then
    "${PYTHON}" - <<'PREFLIGHT' \
        || die "the stored Globus credential could not be read, so every pass would
    fail. Whoever owns the token store runs the login for this account."
import sys

from alcf_tokens.auth import ServiceName, get_service_authorizer

try:
    get_service_authorizer(ServiceName("globus-transfer"))
except Exception as unreadable:
    print(f"{type(unreadable).__name__}: {unreadable}", file=sys.stderr)
    raise SystemExit(1) from unreadable
PREFLIGHT
    say "credential  the stored transfer token reads"
fi

# The base of the facility's IRI API, which is a host at the facility and
# so lives in a file beside the configuration rather than in anything
# tracked. A poller asking iri without it is refused at startup, so it is
# refused here first.
IRI_ENVIRONMENT=""
if [ "${asks_iri}" = yes ]; then
    grep -q '^CORA_IRI_API=.' "${IRI_ENV}" 2>/dev/null || die "WATCH names iri, so ${IRI_ENV}
    has to set CORA_IRI_API to the base of the facility's IRI API, version 2
    included. It is a file rather than a setting here because the address is
    a coordinate this repository does not publish."
    "${PYTHON}" - <<'PREFLIGHT' \
        || die "the stored IRI token could not be read, so every pass would fail.
    Whoever owns the token store runs its login for iri on this account."
import sys

from alcf_tokens.auth import ServiceName, get_access_token

try:
    get_access_token(ServiceName("iri"))
except Exception as unreadable:
    print(f"{type(unreadable).__name__}: {unreadable}", file=sys.stderr)
    raise SystemExit(1) from unreadable
PREFLIGHT
    IRI_ENVIRONMENT="EnvironmentFile=${IRI_ENV}"
    say "iri env     ${IRI_ENV}"
    say "credential  the stored iri token reads"
fi

EPICS_ENVIRONMENT=""
if [ "${reads_records}" = yes ]; then
    if [ -r "${EPICS_ENV}" ]; then
        EPICS_ENVIRONMENT="EnvironmentFile=${EPICS_ENV}"
        say "epics env   ${EPICS_ENV}"
    else
        say "epics env   none, so the service inherits the user manager's"
    fi

    # What each process reads: a feed the scan's progress and file as well
    # as the two ids, a poller only whether the scan is over and whose it is.
    if [ "${PROFILE}" = feed ]; then
        probed="${PREFIX}"
        suffixes="StartScan ScanStatus FullFileName KeeperExecutionId KeeperStepId"
    else
        probed="${SCAN_PREFIX}"
        suffixes="StartScan KeeperExecutionId KeeperStepId"
    fi
    # Unquoted on purpose: one argument per record suffix.
    # shellcheck disable=SC2086
    ABSENT="$("${PYTHON}" - "${probed}" "${EPICS_ENV}" ${suffixes} <<'PREFLIGHT'
import os
import sys

prefix, environment, suffixes = sys.argv[1], sys.argv[2], sys.argv[3:]

# Read before pyepics is imported, because the Channel Access library
# reads its addressing once as it loads and never looks again. Setting
# these afterwards would leave the probe searching a different network
# from the one the service will search, which is a preflight that can
# pass for a beamline where nothing will answer.
#
# Read the way systemd reads the same file for the service, which takes a
# value in one pair of matching quotes without them. An address list of
# several entries has to be quoted there, and kept quoted here the first
# and last entries are not addresses at all, so the probe searched a
# shorter list than the service. Measured at a beamline, where it refused
# an install whose service would have reached every record.
def unquoted(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


if os.path.isfile(environment):
    with open(environment, encoding="utf-8") as settings:
        for line in settings:
            name, assigned, value = line.strip().partition("=")
            if assigned and not name.startswith(("#", ";")):
                os.environ[name.strip()] = unquoted(value.strip())

import epics  # noqa: E402

absent = [
    prefix + suffix
    for suffix in suffixes
    if not epics.PV(prefix + suffix, connection_timeout=5.0).wait_for_connection(timeout=5.0)
]
print(" ".join(absent))
PREFLIGHT
)"
    [ -z "${ABSENT}" ] || die "these records do not answer: ${ABSENT}.
    A reporter that cannot read them starts, reads nothing and reports
    nothing, which looks exactly like a beamline where nothing ran."
    say "records     every one this will read answers"
fi
echo

echo "Unit"
mkdir -p "${ETC}" "${UNIT_DIR}"

sed -e "s|@ROLE@|${ROLE}|g" \
    -e "s|@DEPLOY_HOST@|${DEPLOY_HOST}|g" \
    -e "s|@APP_DIR@|${APP_DIR}|g" \
    -e "s|@CONFIG@|${CONFIG}|g" \
    -e "s|@CA_BUNDLE@|${CA_BUNDLE}|g" \
    -e "s|@EPICS_ENVIRONMENT@|${EPICS_ENVIRONMENT}|g" \
    -e "s|@IRI_ENVIRONMENT@|${IRI_ENVIRONMENT}|g" \
    -e "s|@SOURCE@|${SOURCE}|g" \
    -e "s|@RESTART_SECONDS@|${RESTART_SECONDS}|g" \
    "${SCRIPT_DIR}/cora-reporter.service.in" > "${UNIT_DIR}/${UNIT}"
say "written     ${UNIT_DIR}/${UNIT}"

# Where the journal stands before this start, so the checks below read
# only what arrives after it. A whole-history grep answers with the past
# rather than with this deployment, in both directions: last week's
# success phrase satisfies a process that never started, and last week's
# failures fail an install that went perfectly.
# `|| true` because a unit being installed for the first time has no
# journal at all, and journalctl exits non-zero saying so. Under
# `set -euo pipefail` that aborted the script here, after the unit file
# was written and before it was enabled or started, printing nothing.
# So the first install of any unit left it present, disabled and dead,
# and the second install of the same unit worked, which is why this
# survived. An empty cursor is read below as the whole journal, which
# for a unit that has none is exactly this install's own output.
before="$(journalctl --user -u "${UNIT}" --lines 0 --show-cursor --no-pager 2>/dev/null \
    | sed -n 's/^-- cursor: //p' || true)"

systemctl --user daemon-reload
systemctl --user enable "${UNIT}" >/dev/null
systemctl --user restart "${UNIT}"
say "restarted   ${UNIT}, and nothing else"
echo

echo "Running"
if [ "${PROFILE}" = feed ]; then
    sleep 3
    systemctl --user is-active --quiet "${UNIT}" \
        || die "the service did not stay up. systemctl --user status ${UNIT}"
    if systemctl --user show "${UNIT}" --property=NRestarts --value | grep -qv '^0$'; then
        die "the service is up but has already restarted, so it is failing and
    being brought back. Read journalctl --user -u ${UNIT} before believing it works."
    fi
    say "up, and it has not restarted"
else
    # Active is not enough. A poller that cannot reach the keeper stays
    # active and retries, which from systemd looks exactly like a healthy
    # one with nothing outstanding. What separates them is whether it got as
    # far as saying what it is accounting for.
    since_start() {
        if [ -n "${before}" ]; then
            journalctl --user -u "${UNIT}" --after-cursor "${before}" --no-pager 2>/dev/null || true
        else
            journalctl --user -u "${UNIT}" --no-pager 2>/dev/null || true
        fi
    }

    for _ in $(seq 1 15); do
        since_start | grep -q "accounting for work handed off" && break
        sleep 2
    done
    systemctl --user is-active --quiet "${UNIT}" \
        || die "${UNIT} did not stay up; see: journalctl --user -u ${UNIT}"
    since_start | grep -q "accounting for work handed off" \
        || die "it started and never said what it was accounting for; see: journalctl --user -u ${UNIT}"

    # A pass that fails is reported and the loop carries on, which is right
    # at runtime and is not what a fresh install should look like.
    recent="$(since_start | grep -c "pass failed" || true)"
    [ "${recent}" = "0" ] \
        || die "it started, and ${recent} passes have already failed; see: journalctl --user -u ${UNIT}"
    say "accounting, and no pass has failed"
fi
echo

echo "After a reboot"
# Enabled, pinned and lingering does not bring a unit back after a reboot
# where the home is NFS. A lingering user manager can start before the home
# is mounted, find no units, and never look again, which left every service
# on the central host down for two weeks once. after-boot.sh says why the
# repair is a crontab line on this host.
#
# That line is one per host and names every unit it brings back, so it
# names every reporter pinned here rather than the one installed now:
# arming only this one would write a sibling off it. No guard, unlike a
# conductor. A reporter that comes back reports from then on and moves and
# claims nothing, so nothing about its return waits on a decision, and
# every scan that ends while a feed is down is one the keeper never hears
# about, which argues for having it back sooner.
reporters_here() {
    local file
    for file in "${UNIT_DIR}/cora-reporter.service" "${UNIT_DIR}"/cora-reporter-*.service; do
        [ -f "${file}" ] || continue
        [ "$(sed -n 's/^ConditionHost=//p' "${file}" | head -n 1)" = "${DEPLOY_HOST}" ] || continue
        printf '%s\n' "${file##*/}"
    done
}
units=()
while IFS= read -r unit; do
    if [ -n "${unit}" ]; then
        units+=("${unit}")
    fi
done <<EOF
$(reporters_here)
EOF
armed="$("${SCRIPT_DIR}/after-boot.sh" arm cora-reporter-after-boot "${units[@]}")"
say "armed on ${DEPLOY_HOST}: ${armed}"
say "what it does after a boot: journalctl --user -t cora-reporter-after-boot"

# A poller replaces the watcher, which an installer of its own used to put
# beside this one as cora-watcher.service and cora-watcher-INSTANCE.service,
# running a program that no longer exists. Left in place, each would go on
# running an older copy from its own directory, beside the poller that now
# does its work. Only units pinned to this host, because the directory is
# every host's and the others are theirs to retire; and after the poller
# above is running and armed, so a refusal here leaves a working poller
# behind rather than nothing. The old copies are directories nothing here
# removes.
if [ "${PROFILE}" = poller ]; then
    echo
    echo "The watcher this replaces"
    retired=0
    for old in "${UNIT_DIR}"/cora-watcher.service "${UNIT_DIR}"/cora-watcher-*.service; do
        [ -f "${old}" ] || continue
        [ "$(sed -n 's/^ConditionHost=//p' "${old}" | head -n 1)" = "${DEPLOY_HOST}" ] || continue
        ran="$(sed -n 's/^ExecStart=//p' "${old}" | head -n 1)"
        systemctl --user disable --now "${old##*/}" >/dev/null 2>&1 || true
        rm -f "${old}" "${UNIT_DIR}/default.target.wants/${old##*/}"
        say "retired     ${old##*/}, which ran ${ran}"
        retired=$((retired + 1))
    done
    if [ "${retired}" -gt 0 ]; then
        systemctl --user daemon-reload
    else
        say "none        is pinned to ${DEPLOY_HOST}"
    fi
    disarmed="$("${SCRIPT_DIR}/after-boot.sh" disarm cora-watcher-after-boot)"
    say "after boot  ${disarmed}"
fi
echo

if [ "${PROFILE}" = feed ]; then
    echo "Done. A scan that ends carrying both keeper ids will be reported."
else
    echo "Done. Handed-off work that ends will be accounted for."
fi
echo "Follow it with:"
echo "    journalctl --user -u ${UNIT} -f"
