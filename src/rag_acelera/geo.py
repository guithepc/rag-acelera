"""Approximate place (city, state, country) of an IP, from a local DB-IP Lite database.

Offline on purpose: the lead's IP is never sent to a third-party service, and it is never
stored. Without the file (GEOIP_DB unset or missing) every lookup answers nothing.

DB-IP Lite is CC BY 4.0: the /admin page credits it.
"""

import ipaddress
import logging
from pathlib import Path
from typing import Any, cast

import maxminddb

logger = logging.getLogger(__name__)


class GeoLookup:
    def __init__(self, database: Path | None) -> None:
        self._reader: maxminddb.Reader | None = None
        if database is None:
            return
        if not database.is_file():
            logger.warning("GEOIP_DB %s not found: visits will have no city", database)
            return
        self._reader = maxminddb.open_database(str(database), maxminddb.MODE_MMAP)

    def locate(self, ip: str) -> dict[str, str]:
        if self._reader is None:
            return {}
        try:
            address = ipaddress.ip_address(ip)
        except ValueError:
            return {}
        if not address.is_global:
            return {}
        record = self._reader.get(address)
        if not isinstance(record, dict):
            return {}
        return place_of(cast(dict[str, Any], record))


def place_of(record: dict[str, Any]) -> dict[str, str]:
    """City and state names in English (the only language DB-IP Lite has for them)."""
    place: dict[str, str] = {}
    if city := _name(record.get("city")):
        place["city"] = city
    subdivisions = record.get("subdivisions")
    states = cast(list[Any], subdivisions) if isinstance(subdivisions, list) else []
    if states and (region := _name(states[0])):
        place["region"] = region
    country = record.get("country")
    code = cast(dict[str, Any], country).get("iso_code") if isinstance(country, dict) else None
    if isinstance(code, str):
        place["country"] = code
    return place


def _name(entry: object) -> str | None:
    if not isinstance(entry, dict):
        return None
    names = cast(dict[str, Any], entry).get("names")
    if not isinstance(names, dict):
        return None
    name = cast(dict[str, Any], names).get("en")
    return name if isinstance(name, str) else None
