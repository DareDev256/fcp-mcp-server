"""Clips disconnected from the storyline (Final Cut Pro 13, FCPXML 1.15).

Clip > Disconnect Connected Clips leaves a clip where it is in time while the storyline under it is edited. The
file has no place for such a clip of its own: it still hangs from a storyline clip, on that clip's clock, and
carries ``flags="1"``. So trimming, moving or deleting the storyline clip moves or deletes it too, unless
something hangs it back where it was. :class:`Held` does that once, when an edited timeline is saved, for every
tool that edits one.

Where no storyline clip plays, before the start or past the end, Final Cut hangs it from a placeholder instead:
``<gap flags="2">``, written after the storyline's own items and at its own offset. That gap takes no storyline
time. :func:`lift_placeholders` hangs such a clip from the nearest storyline clip, so nothing that reads the
storyline has to know about them; Final Cut reads that form too and writes its placeholders again.
"""
from __future__ import annotations

import contextvars
import xml.etree.ElementTree as ET
from fractions import Fraction
from typing import Callable, Dict, List, Optional

from .rational import parse_seconds

Insert = Callable[[ET.Element, ET.Element], object]

# Set on an element while its timeline is being edited, so that a copy of it is still known. serialize_xml
# leaves it out of every file.
MARK = '_held'

# The names a request kept in place, for its reply. None outside a request.
KEPT: contextvars.ContextVar[Optional[List[str]]] = contextvars.ContextVar('fcp_disconnected_kept', default=None)


def is_disconnected(item: ET.Element) -> bool:
    """Whether Final Cut holds *item*, which hangs from a storyline clip, at its place in time.

    1 is the only value Final Cut keeps, and only on a connected item: given 2, 4, 8 or a word, or a 1 on a
    storyline clip or gap, it exports the item without the attribute (fcptool, Final Cut 13.0.1).
    """
    return item.get('lane') not in (None, '0') and item.get('flags') == '1'


def is_connected(item: ET.Element, host: ET.Element) -> bool:
    """Whether *item* hangs from *host*, rather than being part of what *host* itself plays.

    A synchronized clip's lanes are its own synced angles and sound, and a <clip>'s laned <audio> is its own.
    """
    if item.get('lane') in (None, '0'):
        return False
    return is_disconnected(item) or not (
        host.tag == 'sync-clip' or (host.tag == 'clip' and item.tag == 'audio'))


def _time(value: Fraction) -> str:
    return f'{value.numerator}s' if value.denominator == 1 else f'{value.numerator}/{value.denominator}s'


def _host_at(at: Fraction, hosts: List[ET.Element]) -> Optional[ET.Element]:
    """The storyline item playing at *at*; past the end the last one, before the start the first."""
    found = None
    for host in hosts:
        if found is None or parse_seconds(host.get('offset', '0s')) <= at:
            found = host
    return found


def _hang(item: ET.Element, host: ET.Element, at: Fraction, insert: Insert) -> None:
    item.set('offset', _time(
        at - parse_seconds(host.get('offset', '0s')) + parse_seconds(host.get('start', '0s'))))
    insert(host, item)


def lift_placeholders(root: ET.Element, insert: Insert = ET.Element.append) -> None:
    """Hang what Final Cut's placeholder gaps hold from the storyline, and drop those gaps."""
    for sequence in root.iter('sequence'):
        spine = sequence.find('spine')
        if spine is None:
            continue
        gaps = [item for item in spine if item.tag == 'gap' and item.get('flags') == '2']
        hosts = [item for item in spine if item.tag != 'transition' and not any(item is gap for gap in gaps)]
        if not hosts:
            continue  # nothing else to hang them from
        for gap in gaps:
            for item in [child for child in gap if child.get('lane') not in (None, '0')]:
                at = _place(item, gap)
                gap.remove(item)
                _hang(item, _host_at(at, hosts), at, insert)
            spine.remove(gap)


def _name(item: ET.Element) -> str:
    if item.get('name'):
        return item.get('name')
    return next((child.get('name') for child in item if child.get('name')), item.tag)


def _place(item: ET.Element, host: ET.Element) -> Fraction:
    return (parse_seconds(host.get('offset', '0s')) - parse_seconds(host.get('start', '0s'))
            + parse_seconds(item.get('offset', '0s')))


class _Item:
    def __init__(self, item: ET.Element, spine: ET.Element, at: Fraction):
        self.item, self.spine, self.at = item, spine, at


class Held:
    """The disconnected items of a document and where each one plays."""

    def __init__(self, root: ET.Element, insert: Insert):
        """*insert* puts a child into a parent in the order Apple's DTD asks for."""
        self.root, self.insert = root, insert
        lift_placeholders(root, insert)
        self.items: Dict[str, _Item] = {}
        for sequence in root.iter('sequence'):
            spine = sequence.find('spine')
            for host in (spine if spine is not None else ()):
                for item in host:
                    if is_disconnected(item):
                        mark = str(len(self.items))
                        item.set(MARK, mark)
                        self.items[mark] = _Item(item, spine, _place(item, host))

    def put_back(self) -> List[str]:
        """Hang every item an edit moved or dropped where it was. Returns their names."""
        if not self.items:
            return []
        where: Dict[str, list] = {mark: [] for mark in self.items}
        for parent in self.root.iter():
            for child in parent:
                if child.get(MARK) in where:
                    where[child.get(MARK)].append((child, parent))
        kept = []
        for mark, held in self.items.items():
            hosts = [h for h in held.spine if h.tag != 'transition']
            here = [(item, host) for item, host in where[mark] if any(host is h for h in hosts)]
            if where[mark] and not here:
                continue  # it went into a compound clip with the clip it hangs from
            if len(here) == 1 and _place(*here[0]) == held.at:
                continue
            item = here[0][0] if here else held.item
            for copy, host in here:
                host.remove(copy)
            host = _host_at(held.at, hosts)
            if host is None:
                host = ET.SubElement(held.spine, 'gap', name='Gap', offset='0s', start='3600s',
                                     duration=_time(held.at + parse_seconds(item.get('duration', '1s'))))
            _hang(item, host, held.at, self.insert)
            kept.append(_name(item))
        return kept


def note(names: List[str]) -> str:
    """The line a reply carries when an edit would otherwise have moved these."""
    shown = ', '.join(f"'{name}'" for name in names[:5]) + (f' and {len(names) - 5} more' if len(names) > 5 else '')
    clips, they = ('disconnected clip', 'it') if len(names) == 1 else ('disconnected clips', 'they')
    return (f"\n\n{len(names)} {clips} kept in place in time: {shown}. Final Cut holds a disconnected clip still "
            f"while the storyline is edited, so {they} did not move with this edit.")
