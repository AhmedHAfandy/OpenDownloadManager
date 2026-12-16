"""One running copy of ODM: layout -> folders -> single-instance lock -> database -> engine.

main() and the tests both use open_session(), so the tests exercise the real start-up path."""
from __future__ import annotations

from dataclasses import dataclass

from odm.app import instance, layout as layout_mod, portable
from odm.app.layout import Layout


class AlreadyRunning(Exception):
    pass


@dataclass
class Session:
    layout: Layout
    manager: object
    lock: object
    prepared: portable.PrepareResult | None

    def close(self) -> None:
        try:
            self.manager.shutdown()
        finally:
            self.manager.db.close()
            if self.lock is not None:
                self.lock.unlock()


def open_session(layout: Layout, aria2: str, download_dir: str | None = None) -> Session:
    from odm.app.main import build_manager
    layout_mod.prepare(layout)
    lock = instance.acquire(layout.data_dir)          # per data folder: Installed and Portable can run together
    if lock is None:
        raise AlreadyRunning(layout.data_dir)
    manager = None
    try:
        manager = build_manager(layout.data_dir, aria2, layout.download_dir or download_dir,
                                strict=layout.mode == layout_mod.MODE_PORTABLE)
        prepared = portable.prepare(manager.db, layout) if layout.mode == layout_mod.MODE_PORTABLE else None
        manager.start()
        return Session(layout, manager, lock, prepared)
    except BaseException:
        if manager is not None:
            try:
                manager.db.close()
            except Exception:
                pass
        lock.unlock()
        raise
