import json
import logging
import os
import tempfile
from pathlib import Path

logger = logging.getLogger("TrackerManager")

TrackerList = list[str]


class TrackerManager:
    """Manages persistent list of BitTorrent trackers."""

    DEFAULT_TRACKERS: TrackerList = [
        "udp://tracker.opentrackr.org:1337/announce",
        "udp://tracker.openbittorrent.com:80/announce",
        "http://tracker.openbittorrent.com:80/announce",
    ]

    def __init__(self, data_dir: str) -> None:
        """
        Initialize TrackerManager.

        Args:
            data_dir: Root data directory. trackers.json will be stored here.
        """
        self.path = Path(data_dir) / "trackers.json"
        # The last load problem written to the log, so it is written once.
        self._reported: str | None = None
        logger.info(f"Resolved trackers.json path: {self.path}")

        # Ensure trackers.json exists with defaults if missing
        if not self.path.exists():
            logger.info("trackers.json missing. Initializing with defaults.")
            self.save(self.DEFAULT_TRACKERS)

    def load(self) -> TrackerList:
        """Load trackers from disk, the defaults when the file is missing or damaged.

        The file is replaced in one step on every save, so no lock is needed.
        """
        try:
            with open(self.path, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                raise ValueError("it does not hold a list")
            trackers = self.normalize(data)
            if data and not trackers:
                raise ValueError("it holds no usable tracker")
        except FileNotFoundError:
            return self.DEFAULT_TRACKERS
        # ValueError covers broken JSON and text that is not UTF-8.
        except (OSError, ValueError, RecursionError) as e:
            problem = f"{type(e).__name__}: {e}"
            if problem != self._reported:
                self._reported = problem
                logger.error(
                    f"Failed to load trackers from {self.path}, using the defaults: {problem}"
                )
            return self.DEFAULT_TRACKERS
        self._reported = None
        return trackers

    def save(self, trackers: TrackerList) -> None:
        """
        Atomically save trackers to disk.
        Each writer stages its own file before replacement.
        """
        normalized = self.normalize(trackers)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path: str | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w", encoding="utf-8", dir=self.path.parent, prefix=".trackers-", delete=False
            ) as f:
                tmp_path = f.name
                json.dump(normalized, f, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp_path, self.path)
            tmp_path = None
            logger.debug(f"Saved {len(normalized)} trackers to {self.path}")
        except OSError as e:
            logger.error(f"Failed to save trackers to {self.path}: {e}")
            raise
        finally:
            if tmp_path is not None:
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass

    def get_trackers(self) -> TrackerList:
        """Get the current list of trackers."""
        return self.load()

    def set_trackers_from_text(self, text: str) -> None:
        """Parse, normalize, and save trackers from a raw text block (one per line)."""
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        self.save(lines)

    def get_default_trackers(self) -> TrackerList:
        """Get the hardcoded default trackers."""
        return self.DEFAULT_TRACKERS

    def normalize(self, trackers: TrackerList) -> TrackerList:
        """
        Normalize trackers:
        1. Trim whitespace
        2. Filter by printable characters and valid protocols (udp, http, https)
        3. Deduplicate case-insensitively (preserving first occurrence)
        """
        seen: set[str] = set()
        normalized: TrackerList = []

        valid_protocols = ("udp://", "http://", "https://")

        for tr in trackers:
            if not isinstance(tr, str):
                continue
            clean = tr.strip()
            if not clean:
                continue
            if not clean.isprintable():
                # Would make the magnet link, and with it the feed, unusable.
                logger.warning("Rejecting a tracker with unprintable characters")
                continue

            # Protocol validation
            if not clean.lower().startswith(valid_protocols):
                logger.warning(f"Rejecting invalid tracker protocol: {clean}")
                continue

            # Case-insensitive deduplication
            lowered = clean.lower()
            if lowered not in seen:
                seen.add(lowered)
                normalized.append(clean)

        return normalized
