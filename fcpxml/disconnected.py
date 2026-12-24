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
from typing import Callable, Dict, Iterable, List, NamedTuple, Optional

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


class _Host(NamedTuple):
    """A storyline item things can hang from. In an audition that is its pick, which plays at the audition's place."""

    elem: ET.Element
    at: Fraction
    start: Fraction

    def place(self, item: ET.Element) -> Fraction:
        """Where *item*, hanging from this, plays on the timeline."""
        return self.at - self.start + parse_seconds(item.get('offset', '0s'))


def _hosts(items: Iterable[ET.Element], origin: Fraction) -> List[_Host]:
    """The storyline items among *items*. One that writes no offset plays where the one before it ends."""
    found, running = [], origin
    for item in items:
        if item.tag == 'transition':
            continue
        pick = item[0] if item.tag == 'audition' and len(item) else item
        at = parse_seconds(item.get('offset')) if item.get('offset') is not None else running
        found.append(_Host(pick, at, parse_seconds(pick.get('start', '0s'))))
        running = at + parse_seconds(pick.get('duration', '0s'))
    return found


def _host_at(at: Fraction, hosts: List[_Host]) -> Optional[_Host]:
    """The one playing at *at*; past the end the last, before the start the first."""
    found = None
    for host in hosts:
        if found is None or host.at <= at:
            found = host
    return found


def _hang(item: ET.Element, host: _Host, at: Fraction, insert: Insert) -> None:
    item.set('offset', _time(at - host.at + host.start))
    insert(host.elem, item)


def _origin(sequence: ET.Element) -> Fraction:
    return parse_seconds(sequence.get('tcStart', '0s'))


def lift_placeholders(root: ET.Element, insert: Insert = ET.Element.append) -> None:
    """Hang what Final Cut's placeholder gaps hold from the storyline, and drop those gaps."""
    for sequence in root.iter('sequence'):
        spine = sequence.find('spine')
        if spine is None:
            continue
        gaps = [item for item in spine if item.tag == 'gap' and item.get('flags') == '2']
        hosts = _hosts((item for item in spine if not any(item is gap for gap in gaps)), _origin(sequence))
        if not hosts:
            continue  # nothing else to hang them from
        for gap in gaps:
            held = _hosts([gap], Fraction(0))[0]
            for item in [child for child in gap if child.get('lane') not in (None, '0')]:
                at = held.place(item)
                gap.remove(item)
                _hang(item, _host_at(at, hosts), at, insert)
            spine.remove(gap)


def _name(item: ET.Element) -> str:
    if item.get('name'):
        return item.get('name')
    return next((child.get('name') for child in item if child.get('name')), item.tag)


class _Item:
    def __init__(self, item: ET.Element, spine: ET.Element, origin: Fraction, at: Fraction):
        self.item, self.spine, self.origin, self.at = item, spine, origin, at


class Held:
    """The disconnected items of a document and where each one plays."""

    def __init__(self, root: ET.Element, insert: Insert):
        """*insert* puts a child into a parent in the order Apple's DTD asks for."""
        self.root, self.insert = root, insert
        lift_placeholders(root, insert)
        self.items: Dict[str, _Item] = {}
        for sequence in root.iter('sequence'):
            spine = sequence.find('spine')
            if spine is None:
                continue
            for host in _hosts(spine, _origin(sequence)):
                for item in host.elem:
                    if is_disconnected(item):
                        mark = str(len(self.items))
                        item.set(MARK, mark)
                        self.items[mark] = _Item(item, spine, _origin(sequence), host.place(item))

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
            hosts = _hosts(held.spine, held.origin)
            here = [(item, host) for item, parent in where[mark] for host in hosts if parent is host.elem]
            if where[mark] and not here:
                continue  # it went into a compound clip with the clip it hangs from
            if len(here) == 1 and here[0][1].place(here[0][0]) == held.at:
                continue
            item = here[0][0] if here else held.item
            for copy, host in here:
                host.elem.remove(copy)
            host = _host_at(held.at, hosts)
            if host is None:
                # Nothing is left on the storyline: a gap long enough to hold it takes over.
                long = max(held.at - held.origin, Fraction(0)) + parse_seconds(item.get('duration', '1s'))
                ET.SubElement(held.spine, 'gap', name='Gap', offset=_time(held.origin), start='3600s',
                              duration=_time(long))
                host = _hosts(held.spine, held.origin)[0]
            _hang(item, host, held.at, self.insert)
            kept.append(_name(item))
        return kept


def note(names: List[str]) -> str:
    """The line a reply carries when an edit would otherwise have moved these."""
    shown = ', '.join(f"'{name}'" for name in names[:5]) + (f' and {len(names) - 5} more' if len(names) > 5 else '')
    clips, they = ('disconnected clip', 'it') if len(names) == 1 else ('disconnected clips', 'they')
    return (f"\n\n{len(names)} {clips} kept in place in time: {shown}. Final Cut holds a disconnected clip still "
            f"while the storyline is edited, so {they} did not move with this edit.")
