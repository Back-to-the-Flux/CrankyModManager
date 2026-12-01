"""Pull the Nexus mod ID, version and date out of archive / section names."""
import datetime as dt
import re
from dataclasses import dataclass

# Fluffy downloads: "<Name> <ModId> <Version> <yyyy-MM-ddTHH-mmZ> <hash>"
FLUFFY_RX = re.compile(r"^(?P<name>.+?) (?P<id>\d+) (?P<ver>\S+) (?P<ts>\d{4}-\d{2}-\d{2}T\d{2}-\d{2}Z) \S+$")
# Manual Nexus downloads: "<Name>-<ModId>-<ver-sion>-<unixtime>"
NEXUS_RX = re.compile(r"^(?P<name>.+?)-(?P<id>\d+)-(?P<ver>[0-9A-Za-z]+(?:-[0-9A-Za-z]+)*?)-(?P<unix>\d{9,11})$")


@dataclass
class NexusName:
    name: str
    mod_id: int
    version: str
    date: dt.datetime = None     # when Fluffy downloaded it / when Nexus received the upload (UTC)


def parse(stem: str):
    m = FLUFFY_RX.match(stem)
    if m:
        when = dt.datetime.strptime(m["ts"], "%Y-%m-%dT%H-%MZ").replace(tzinfo=dt.timezone.utc)
        return NexusName(m["name"], int(m["id"]), m["ver"], when)
    m = NEXUS_RX.match(stem)
    if m:
        when = dt.datetime.fromtimestamp(int(m["unix"]), dt.timezone.utc)
        return NexusName(m["name"], int(m["id"]), m["ver"].replace("-", "."), when)
    return None
