"""``metering.json``: the user's own periods, read, checked and written in one place."""

from __future__ import annotations

import json
import os
import threading
import unittest
from unittest import mock

from helpers import TempHomeTestCase
from tokentempo import locking, ownentries, paths
from tokentempo.ownentries import Entry, Refused

HOUR = 3600
T0 = 1_801_659_600  # a full hour
END = T0 + 48 * HOUR


def stored(*periods: object, version: object = 1) -> bytes:
    return json.dumps({"version": version, "periods": list(periods)}).encode()


def raw(start: object = T0, end: object = None, factor: object = 4.0) -> dict:
    return {"start": start, "end": end, "factor": factor}


class LoadTests(TempHomeTestCase):
    def test_without_a_file_there_is_no_entry(self) -> None:
        self.assertEqual(ownentries.load(), [])

    def test_entries_come_out_by_start(self) -> None:
        paths.metering_file().write_bytes(stored(raw(END, None, 0.5), {"start": T0, "end": END, "ignore": True}))
        self.assertEqual(ownentries.load(), [Entry(T0, END, None, True), Entry(END, None, 0.5, False)])

    def test_a_damaged_file_is_told_apart_from_a_missing_one(self) -> None:
        nan = b'{"version": 1, "periods": [{"start": NaN, "end": null, "factor": 4}]}'
        bad = [b"", b"{", b"[]", b"3", b"\xff\xfe", b'{"version": 1}', b'{"version": 1, "periods": {}}',
               stored(version=2), stored(version=True), stored("x"), stored(None), nan,
               stored(raw(factor=float("nan"))), stored(raw(factor=float("inf"))), stored(raw(factor=10 ** 400)),
               stored(raw(factor="4")), stored(raw(factor=True)), stored(raw(factor=20.1)), stored(raw(factor=0.049)),
               stored(raw(factor=None)), stored(raw(start=10 ** 400)), stored(raw(start=-HOUR)),
               stored(raw(start="x")), stored(raw(start=None)), stored(raw(start=T0 + 1)), stored(raw(end=T0)),
               stored(raw(end=T0 - HOUR)), stored(raw(end="x")), stored({"start": T0, "factor": 4}),
               stored(dict(raw(end=END), ignore=True)), stored({"start": T0, "end": None, "ignore": True}),
               stored(dict(raw(end=END), ignore="yes")), stored(dict(raw(), note="x")),
               stored(raw(), raw(end=END)),                                              # the same start
               stored(raw(end=END), raw(T0 + HOUR, END)),                                # two with an end overlap
               stored(raw(factor=20.0), raw(END, None, 20.0)),                           # lasting ones together
               b"[" * 50_000, b'{"version": 1, "periods": ' + b"[" * 30_000,
               stored() + b" " * ownentries.SIZE_LIMIT, b"9" * 6000]
        for content in bad:
            with self.subTest(content=content[:80]):
                paths.metering_file().write_bytes(content)
                self.assertIsNone(ownentries.load())

    def test_adjacent_entries_and_a_lasting_one_over_them_are_fine(self) -> None:
        paths.metering_file().write_bytes(stored(raw(end=END), raw(END, END + HOUR), raw(T0 + HOUR)))
        self.assertEqual(len(ownentries.load()), 3)

    def test_a_folder_or_a_pipe_in_its_place_is_damaged_and_never_blocks(self) -> None:
        paths.metering_file().mkdir()
        self.assertIsNone(ownentries.load())
        paths.metering_file().rmdir()
        os.mkfifo(paths.metering_file())
        self.assertIsNone(ownentries.load())


class ChangeTests(TempHomeTestCase):
    def content(self) -> bytes:
        return paths.metering_file().read_bytes()

    def test_add_writes_the_form_of_version_1_for_the_owner_only(self) -> None:
        ownentries.add(Entry(END, None, 4.0, False))
        ownentries.add(Entry(T0, END, None, True))
        self.assertEqual(json.loads(self.content()), {"version": 1, "periods": [
            {"start": T0, "end": END, "ignore": True}, {"start": END, "end": None, "factor": 4.0}]})
        self.assertEqual(paths.metering_file().stat().st_mode & 0o777, 0o600)

    def test_every_refused_call_leaves_the_file_byte_for_byte(self) -> None:
        ownentries.add(Entry(T0, END, 4.0, False))
        ownentries.add(Entry(END, None, 20.0, False))
        before = self.content()
        for entry, reason in ((Entry(T0, None, 2.0, False), "same_start"),
                              (Entry(T0 + HOUR, END + HOUR, 2.0, False), "overlap"),
                              (Entry(T0 - HOUR, T0 + HOUR, None, True), "overlap"),
                              (Entry(END + HOUR, END + HOUR, 2.0, False), "order"),
                              (Entry(END + HOUR, T0, 2.0, False), "order"),
                              (Entry(END + HOUR, None, 21.0, False), "factor"),
                              (Entry(END + HOUR, None, float("nan"), False), "factor"),
                              (Entry(END + HOUR, None, 2.0, False), "together"),
                              (Entry(END + HOUR, None, None, True), "ignore_open"),
                              (Entry(END + HOUR, END + 2 * HOUR, 2.0, True), "ignore_factor"),
                              (Entry(10 ** 12, None, 2.0, False), "time")):
            with self.subTest(entry=entry):
                with self.assertRaises(Refused) as refused:
                    ownentries.add(entry)
                self.assertEqual(refused.exception.reason, reason)
                self.assertEqual(self.content(), before)

    def test_remove_takes_the_entry_with_that_start(self) -> None:
        ownentries.add(Entry(T0, END, 4.0, False))
        ownentries.add(Entry(END, None, 2.0, False))
        self.assertEqual(ownentries.remove(T0), Entry(T0, END, 4.0, False))
        self.assertEqual(ownentries.load(), [Entry(END, None, 2.0, False)])
        before = self.content()
        with self.assertRaises(Refused) as refused:
            ownentries.remove(T0)
        self.assertEqual((refused.exception.reason, self.content()), ("not_found", before))

    def test_remove_does_not_leave_lasting_entries_beyond_the_range(self) -> None:
        for i, factor in enumerate((10.0, 0.1, 10.0)):
            ownentries.add(Entry(T0 + i * HOUR, None, factor, False))
        before = self.content()
        with self.assertRaises(Refused) as refused:
            ownentries.remove(T0 + HOUR)
        self.assertEqual((refused.exception.reason, self.content()), ("together", before))

    def test_a_damaged_file_is_never_written_over(self) -> None:
        paths.metering_file().write_text("{")
        for call in (lambda: ownentries.add(Entry(T0, None, 2.0, False)), lambda: ownentries.remove(T0)):
            with self.assertRaises(Refused) as refused:
                call()
            self.assertEqual(refused.exception.reason, "damaged")
        self.assertEqual(self.content(), b"{")

    def test_two_adds_at_once_lose_no_entry(self) -> None:
        inside, go = threading.Event(), threading.Event()
        real = ownentries.write_json_atomic

        def slow(path, data):
            if not inside.is_set():
                inside.set()
                go.wait(.3)
            real(path, data)

        with mock.patch.object(ownentries, "write_json_atomic", slow):
            first = threading.Thread(target=ownentries.add, args=(Entry(T0, None, 2.0, False),))
            first.start()
            inside.wait(5)
            ownentries.add(Entry(END, None, 2.0, False))
            first.join()
        self.assertEqual([e.start for e in ownentries.load()], [T0, END])

    def test_a_held_lock_refuses(self) -> None:
        with locking.exclusive(paths.metering_lock_file()), mock.patch.object(locking, "LOCK_WAIT_SECONDS", .05):
            with self.assertRaises(Refused) as refused:
                ownentries.add(Entry(T0, None, 2.0, False))
        self.assertEqual(refused.exception.reason, "busy")


if __name__ == "__main__":
    unittest.main()
