"""
Unit tests for AssignmentPersistence record merging and the lease round-trip.

Why this file exists
--------------------
``src/core/assignment_persistence.py`` had no dedicated test module. That gap
hid a real defect: ``save_assignment`` replaced a worker's cached record
wholesale on every call, so everything
``AssignmentLeaseManager._persist_lease`` wrote onto the record --
``lease_expires``, ``lease_renewed_at``, ``renewal_count``,
``progress_percentage``, ``update_timestamps``, ``merge_conflict_extensions``
-- was discarded before it reached disk, and ``assigned_at`` was reset to *now*
on every progress report.

Because ``load_active_leases`` defaults a missing ``lease_expires`` to *now*,
every lease rehydrated after a restart was born already expiring. The existing
tests passed throughout, because they asserted that ``_persist_lease`` mutated
the dict handed back by ``get_assignment`` -- which it did, on an object that
was then thrown away.

The defect was found while adding the ADR-0012 D11 ``lease_epoch``, which has
the same durability requirement: if the epoch does not survive a restart, the
fencing token silently stops fencing.

``TestLeaseRoundTrip`` is the regression test for the original bug: it drives
the real ``AssignmentPersistence`` (no mocks) through persist-then-rehydrate
and asserts the lease state actually survives.
"""

import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest

from src.core.assignment_lease import AssignmentLease, AssignmentLeaseManager
from src.core.assignment_persistence import AssignmentPersistence

pytestmark = pytest.mark.unit


@pytest.fixture
def persistence(tmp_path: Path) -> AssignmentPersistence:
    """
    Create a real AssignmentPersistence rooted in a temp directory.

    Parameters
    ----------
    tmp_path : Path
        pytest-provided isolated directory, so no test can reach the
        production ``data/`` tree (issue #724).

    Returns
    -------
    AssignmentPersistence
        Persistence layer backed by ``tmp_path/assignments``.
    """
    return AssignmentPersistence(storage_dir=tmp_path / "assignments")


class TestSaveAssignmentMerging:
    """save_assignment must not clobber fields other subsystems wrote."""

    @pytest.mark.asyncio
    async def test_preserves_lease_fields_for_the_same_task(
        self, persistence: AssignmentPersistence
    ) -> None:
        """Re-saving the same task keeps previously merged lease fields."""
        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"renewal_count": 2, "progress_percentage": 30}
        )

        await persistence.save_assignment("agent-1", "task-1", {"name": "Build API"})

        record = await persistence.get_assignment("agent-1")
        assert record is not None
        assert record["renewal_count"] == 2
        assert record["progress_percentage"] == 30
        assert record["task_data"] == {"name": "Build API"}

    @pytest.mark.asyncio
    async def test_preserves_original_assigned_at_for_the_same_task(
        self, persistence: AssignmentPersistence
    ) -> None:
        """assigned_at is not reset on every save.

        It previously was, which corrupted every "time spent on task"
        calculation the moment an agent reported any progress.
        """
        await persistence.save_assignment("agent-1", "task-1", {"name": "Build API"})
        original = (await persistence.get_assignment("agent-1"))["assigned_at"]

        await persistence.save_assignment("agent-1", "task-1", {"name": "Build API v2"})

        assert (await persistence.get_assignment("agent-1"))["assigned_at"] == original

    @pytest.mark.asyncio
    async def test_new_task_drops_stale_lease_fields(
        self, persistence: AssignmentPersistence
    ) -> None:
        """Reassigning the worker to a different task starts a clean record."""
        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"renewal_count": 2, "progress_percentage": 30}
        )

        await persistence.save_assignment("agent-1", "task-2", {"name": "Other work"})

        record = await persistence.get_assignment("agent-1")
        assert record is not None
        assert record["task_id"] == "task-2"
        assert "renewal_count" not in record
        assert "progress_percentage" not in record


class TestUpdateAssignmentFields:
    """The merge path used by the lease manager."""

    @pytest.mark.asyncio
    async def test_creates_the_record_when_absent(
        self, persistence: AssignmentPersistence
    ) -> None:
        """A lease is created before the assignment row exists.

        A method that skipped missing records would drop the D11 fencing
        token for every freshly-claimed task.
        """
        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"renewal_count": 1}
        )

        record = await persistence.get_assignment("agent-1")
        assert record is not None
        assert record["task_id"] == "task-1"
        assert record["renewal_count"] == 1

    @pytest.mark.asyncio
    async def test_merges_onto_an_existing_record(
        self, persistence: AssignmentPersistence
    ) -> None:
        """Successive merges accumulate rather than replace."""
        await persistence.save_assignment("agent-1", "task-1", {"name": "Build API"})

        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"renewal_count": 2}
        )
        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"progress_percentage": 60}
        )

        record = await persistence.get_assignment("agent-1")
        assert record is not None
        assert record["renewal_count"] == 2
        assert record["progress_percentage"] == 60
        assert record["task_data"] == {"name": "Build API"}

    @pytest.mark.asyncio
    async def test_survives_a_reload_from_disk(
        self, persistence: AssignmentPersistence, tmp_path: Path
    ) -> None:
        """Merged fields are written to disk, not just the in-memory cache."""
        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"renewal_count": 9}
        )

        reopened = AssignmentPersistence(storage_dir=tmp_path / "assignments")
        assignments = await reopened.load_assignments()

        assert assignments["agent-1"]["renewal_count"] == 9


class TestReleasedAssignmentIsNotResurrected:
    """A stale lease write must not recreate a released assignment.

    ``_persist_lease`` used to skip the write entirely when
    ``get_assignment`` returned None, which incidentally guarded against
    this. Creating the record unconditionally (needed because
    ``create_lease`` runs before the row exists) removed that guard: a
    renewal or merge-conflict extension already in flight when a
    completion, recovery, or unassignment removes the record would
    resurrect it -- leaving a TODO task falsely assigned on disk and
    rehydrating a stale lease after a restart.
    """

    @pytest.mark.asyncio
    async def test_absent_record_is_not_created_when_creation_is_refused(
        self, persistence: AssignmentPersistence
    ) -> None:
        """create_if_absent=False leaves a removed record removed."""
        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"renewal_count": 1}, create_if_absent=False
        )

        assert await persistence.get_assignment("agent-1") is None

    @pytest.mark.asyncio
    async def test_removed_record_stays_removed(
        self, persistence: AssignmentPersistence
    ) -> None:
        """A late write after remove_assignment does not resurrect the row."""
        await persistence.save_assignment("agent-1", "task-1", {"name": "Build API"})
        await persistence.remove_assignment("agent-1")

        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"renewal_count": 5}, create_if_absent=False
        )

        assert await persistence.get_assignment("agent-1") is None

    @pytest.mark.asyncio
    async def test_reassigned_worker_is_not_clobbered(
        self, persistence: AssignmentPersistence
    ) -> None:
        """A late write for the old task does not overwrite the new one."""
        await persistence.save_assignment("agent-1", "task-2", {"name": "New work"})

        await persistence.update_assignment_fields(
            "agent-1", "task-1", {"renewal_count": 5}, create_if_absent=False
        )

        record = await persistence.get_assignment("agent-1")
        assert record is not None
        assert record["task_id"] == "task-2"
        assert "renewal_count" not in record

    @pytest.mark.asyncio
    async def test_live_lease_still_creates_the_record(self, tmp_path: Path) -> None:
        """A freshly-claimed lease still persists (the reason creation exists).

        ``create_lease`` inserts into ``active_leases`` before calling
        ``_persist_lease``, so the lease is live and creation is allowed.
        """
        manager = AssignmentLeaseManager(
            Mock(), AssignmentPersistence(tmp_path / "assignments")
        )

        await manager.create_lease("task-1", "agent-1")

        record = await manager.assignment_persistence.get_assignment("agent-1")
        assert record is not None
        assert record["task_id"] == "task-1"
        assert "lease_expires" in record

    @pytest.mark.asyncio
    async def test_persist_for_a_released_lease_does_not_recreate(
        self, tmp_path: Path
    ) -> None:
        """Persisting a lease no longer in active_leases is a no-op."""
        store = AssignmentPersistence(tmp_path / "assignments")
        manager = AssignmentLeaseManager(Mock(), store)
        lease = await manager.create_lease("task-1", "agent-1")

        # Simulate the completion path: record removed, lease dropped.
        await store.remove_assignment("agent-1")
        manager.active_leases.pop("task-1")

        await manager._persist_lease(lease)

        assert await store.get_assignment("agent-1") is None


class TestHeartbeatDurability:
    """Heartbeat extensions must survive a restart."""

    @pytest.mark.asyncio
    async def test_touch_lease_persists_an_extension(self, tmp_path: Path) -> None:
        """When touch_lease advances the expiry, the new expiry is persisted.

        Otherwise a restart inside the extended window restores the older
        expiry and recovers work from an agent whose heartbeat had
        successfully extended its lease.
        """
        store = AssignmentPersistence(tmp_path / "assignments")
        # Aggressive mode: the adaptive window genuinely extends the lease.
        manager = AssignmentLeaseManager(Mock(), store, default_lease_hours=0.05)
        await manager.create_lease("task-1", "agent-1")

        touched = await manager.touch_lease("agent-1")

        assert touched is True
        expiry = manager.active_leases["task-1"].lease_expires
        record = await store.get_assignment("agent-1")
        assert record is not None
        assert record["lease_expires"] == expiry.isoformat()

    @pytest.mark.asyncio
    async def test_touch_lease_survives_a_restart(self, tmp_path: Path) -> None:
        """A rehydrated lease carries the heartbeat-extended expiry."""
        storage = tmp_path / "assignments"
        manager = AssignmentLeaseManager(
            Mock(), AssignmentPersistence(storage), default_lease_hours=0.05
        )
        await manager.create_lease("task-1", "agent-1")
        await manager.touch_lease("agent-1")
        extended = manager.active_leases["task-1"].lease_expires

        reader = AssignmentLeaseManager(Mock(), AssignmentPersistence(storage))
        await reader.load_active_leases()

        assert reader.active_leases["task-1"].lease_expires == extended


class TestGracePeriodDurability:
    """The per-lease adaptive grace period must survive a restart."""

    @pytest.mark.asyncio
    async def test_grace_period_round_trips(self, tmp_path: Path) -> None:
        """A lease's adaptive grace is restored, not reset to the global default.

        ``check_expired_leases`` uses ``lease.grace_period_seconds`` when
        set and falls back to the global default otherwise, so losing it
        recovers tail-phase work earlier than intended.
        """
        storage = tmp_path / "assignments"
        writer = AssignmentLeaseManager(Mock(), AssignmentPersistence(storage))
        lease = AssignmentLease(
            task_id="task-1",
            agent_id="agent-1",
            assigned_at=datetime.now(timezone.utc),
            lease_expires=datetime.now(timezone.utc) + timedelta(hours=1),
            last_renewed=datetime.now(timezone.utc),
            grace_period_seconds=90.0,
        )
        # Mirror create_lease: the lease is live before it is persisted.
        writer.active_leases["task-1"] = lease
        writer.active_leases["task-1"] = lease
        await writer._persist_lease(lease)

        reader = AssignmentLeaseManager(Mock(), AssignmentPersistence(storage))
        await reader.load_active_leases()

        assert reader.active_leases["task-1"].grace_period_seconds == 90.0

    @pytest.mark.asyncio
    async def test_missing_grace_period_rehydrates_as_none(
        self, tmp_path: Path
    ) -> None:
        """Legacy records without the field fall back to the global default."""
        storage = tmp_path / "assignments"
        store = AssignmentPersistence(storage)
        now = datetime.now(timezone.utc)
        await store.update_assignment_fields(
            "agent-1",
            "task-1",
            {
                "lease_expires": (now + timedelta(hours=1)).isoformat(),
                "lease_renewed_at": now.isoformat(),
            },
        )

        reader = AssignmentLeaseManager(Mock(), AssignmentPersistence(storage))
        await reader.load_active_leases()

        assert reader.active_leases["task-1"].grace_period_seconds is None


class TestLeaseRoundTrip:
    """Regression test for the discarded-lease-state defect."""

    @pytest.mark.asyncio
    async def test_lease_state_survives_persist_then_rehydrate(
        self, tmp_path: Path
    ) -> None:
        """A persisted lease rehydrates with its state and expiry intact.

        Drives the real persistence layer end to end. Before the fix,
        ``lease_expires`` never reached disk, so ``load_active_leases``
        fell back to its current-time default and every rehydrated lease
        was born expiring.
        """
        storage = tmp_path / "assignments"
        expires_at = datetime.now(timezone.utc) + timedelta(hours=3)

        writer = AssignmentLeaseManager(Mock(), AssignmentPersistence(storage))
        lease = AssignmentLease(
            task_id="task-1",
            agent_id="agent-1",
            assigned_at=datetime.now(timezone.utc),
            lease_expires=expires_at,
            last_renewed=datetime.now(timezone.utc),
            renewal_count=3,
            progress_percentage=60,
            merge_conflict_extensions=1,
        )
        # Mirror create_lease: the lease is live before it is persisted.
        # _persist_lease refuses to create a record for a lease that is
        # not in active_leases, so a released lease cannot be resurrected.
        writer.active_leases["task-1"] = lease
        await writer._persist_lease(lease)

        reader = AssignmentLeaseManager(Mock(), AssignmentPersistence(storage))
        await reader.load_active_leases()

        rehydrated = reader.active_leases["task-1"]
        assert rehydrated.renewal_count == 3
        assert rehydrated.progress_percentage == 60
        assert rehydrated.merge_conflict_extensions == 1
        assert not rehydrated.is_expired
        assert abs((rehydrated.lease_expires - expires_at).total_seconds()) < 1


class TestVoidedClaims:
    """Issue #963: after a redo, only a fresh claimant may close the card."""

    @pytest.mark.asyncio
    async def test_a_void_is_remembered_across_a_reload(self, tmp_path: Path) -> None:
        """A fresh store reading the same folder still refuses a past holder."""
        first = AssignmentPersistence(storage_dir=tmp_path)
        await first.void_claims_on("check-1")

        reloaded = AssignmentPersistence(storage_dir=tmp_path)

        assert await reloaded.completion_refused_after_void("check-1", "checker")

    @pytest.mark.asyncio
    async def test_an_agent_that_claimed_since_the_void_may_close(
        self, tmp_path: Path
    ) -> None:
        """A fresh claim is allowed; any other agent still is not."""
        store = AssignmentPersistence(storage_dir=tmp_path)
        await store.void_claims_on("check-1")

        await store.record_claim("check-1", "fresh")

        assert (
            await store.completion_refused_after_void("check-1", "fresh"),
            await store.completion_refused_after_void("check-1", "checker"),
        ) == (False, True)

    @pytest.mark.asyncio
    async def test_a_second_void_forgets_earlier_claims(self, tmp_path: Path) -> None:
        """A claim before the latest redo is a claim on replaced work."""
        store = AssignmentPersistence(storage_dir=tmp_path)
        await store.void_claims_on("check-1")
        await store.record_claim("check-1", "fresh")

        await store.void_claims_on("check-1")

        assert await store.completion_refused_after_void("check-1", "fresh")

    @pytest.mark.asyncio
    async def test_a_card_never_voided_refuses_nobody(self, tmp_path: Path) -> None:
        """The ordinary late completion (issue #667) is untouched."""
        store = AssignmentPersistence(storage_dir=tmp_path)

        assert not await store.completion_refused_after_void("check-1", "anyone")

    @pytest.mark.asyncio
    async def test_a_card_claimed_and_never_voided_is_not_voided(
        self, tmp_path: Path
    ) -> None:
        """Another agent's claim is not a redo: that refusal has its own words."""
        store = AssignmentPersistence(storage_dir=tmp_path)
        await store.record_claim("card-1", "worker")

        assert not await store.completion_refused_after_void("card-1", "anyone")


class TestRememberedClaims:
    """Issue #1156: which agents were given a card, kept past the claim itself."""

    @pytest.mark.asyncio
    async def test_saving_an_assignment_records_the_claim(self, tmp_path: Path) -> None:
        """Giving a card to an agent is what puts the agent on the record."""
        store = AssignmentPersistence(storage_dir=tmp_path)

        await store.save_assignment("worker", "card-1", {})

        assert (
            await store.has_claimed("card-1", "worker"),
            await store.has_claimed("card-1", "stranger"),
            await store.has_claimed("card-2", "worker"),
        ) == (True, False, False)

    @pytest.mark.asyncio
    async def test_a_claim_outlives_its_release_and_a_restart(
        self, tmp_path: Path
    ) -> None:
        """A lapsed lease removes the assignment row; the claim stays known."""
        first = AssignmentPersistence(storage_dir=tmp_path)
        await first.save_assignment("worker", "card-1", {})
        await first.remove_assignment("worker")

        reloaded = AssignmentPersistence(storage_dir=tmp_path)

        assert await reloaded.has_claimed("card-1", "worker")

    @pytest.mark.asyncio
    async def test_a_second_agents_claim_keeps_the_first(self, tmp_path: Path) -> None:
        """A recovered card has two agents on its record."""
        store = AssignmentPersistence(storage_dir=tmp_path)
        await store.save_assignment("first", "card-1", {})
        await store.save_assignment("second", "card-1", {})

        assert await store.has_claimed("card-1", "first")

    @pytest.mark.asyncio
    async def test_a_void_forgets_who_had_claimed_the_card(
        self, tmp_path: Path
    ) -> None:
        """After a redo (#963) an earlier claim is no claim."""
        store = AssignmentPersistence(storage_dir=tmp_path)
        await store.save_assignment("checker", "check-1", {})

        await store.void_claims_on("check-1")

        assert not await store.has_claimed("check-1", "checker")

    @pytest.mark.asyncio
    async def test_work_under_way_at_an_upgrade_counts_as_claimed(
        self, tmp_path: Path
    ) -> None:
        """A data folder from before this record has only assignment rows."""
        (tmp_path / "assignments.json").write_text(
            json.dumps({"worker": {"task_id": "card-1", "task_data": {}}})
        )

        store = AssignmentPersistence(storage_dir=tmp_path)

        assert await store.has_claimed("card-1", "worker")

    @pytest.mark.asyncio
    async def test_a_row_left_from_before_a_void_is_not_a_claim(
        self, tmp_path: Path
    ) -> None:
        """An assignment row that outlived a void does not undo it on restart."""
        first = AssignmentPersistence(storage_dir=tmp_path)
        await first.save_assignment("checker", "check-1", {})
        await first.void_claims_on("check-1")

        reloaded = AssignmentPersistence(storage_dir=tmp_path)

        assert not await reloaded.has_claimed("check-1", "checker")

    @pytest.mark.asyncio
    async def test_an_unreadable_record_knows_no_claims(self, tmp_path: Path) -> None:
        """A damaged file refuses a late report rather than accepting anyone's."""
        (tmp_path / "task_claims.json").write_text("{not json")

        store = AssignmentPersistence(storage_dir=tmp_path)

        assert not await store.has_claimed("card-1", "worker")

    @pytest.mark.asyncio
    async def test_a_void_recorded_before_this_store_still_counts(
        self, tmp_path: Path
    ) -> None:
        """Codex P2 on #1157: ``voided_claims.json`` is where #963 kept voids.

        The assignment row is one that outlived the redo; without the old
        file it would read as a claim that still counts.
        """
        (tmp_path / "voided_claims.json").write_text(
            json.dumps(
                {"check-1": {"voided_at": "2026-12-21", "claimed_since": ["fresh"]}}
            )
        )
        (tmp_path / "assignments.json").write_text(
            json.dumps({"checker": {"task_id": "check-1", "task_data": {}}})
        )

        store = AssignmentPersistence(storage_dir=tmp_path)

        assert (
            await store.has_claimed("check-1", "checker"),
            await store.has_claimed("check-1", "fresh"),
            await store.completion_refused_after_void("check-1", "checker"),
        ) == (False, True, True)

    @pytest.mark.asyncio
    async def test_a_failed_write_leaves_the_earlier_record(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The file is replaced whole or not at all, with nothing left behind."""
        store = AssignmentPersistence(storage_dir=tmp_path)
        await store.record_claim("card-1", "worker")
        before = (tmp_path / "task_claims.json").read_text()

        def _fail(self: Path, target: Path) -> Path:
            raise OSError("disk full")

        monkeypatch.setattr(Path, "replace", _fail)
        with pytest.raises(OSError):
            await store.record_claim("card-2", "worker")

        assert (
            (tmp_path / "task_claims.json").read_text(),
            list(tmp_path.glob("*.tmp")),
        ) == (before, [])

    @pytest.mark.asyncio
    async def test_a_cancelled_write_cannot_land_after_a_later_one(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Codex P2 on #1157: a thread goes on writing after its caller is gone.

        The claim's write is held up, its caller is cancelled, and a redo
        voids the card. The void must be what the file ends up saying.
        """
        store = AssignmentPersistence(storage_dir=tmp_path)
        started, go_on = threading.Event(), threading.Event()
        real_write = Path.write_text

        def _held_up(self: Path, content: str) -> int:
            if not started.is_set():
                started.set()
                go_on.wait(5)
            return real_write(self, content)

        monkeypatch.setattr(Path, "write_text", _held_up)
        claim = asyncio.create_task(store.record_claim("check-1", "checker"))
        await asyncio.to_thread(started.wait, 5)
        claim.cancel()
        void = asyncio.create_task(store.void_claims_on("check-1"))
        await asyncio.sleep(0.05)  # time for the void to go first, if it can
        go_on.set()
        await asyncio.gather(claim, void, return_exceptions=True)
        await asyncio.sleep(0.05)  # time for an abandoned writer to finish

        reloaded = AssignmentPersistence(storage_dir=tmp_path)
        assert (
            claim.cancelled(),
            await reloaded.has_claimed("check-1", "checker"),
        ) == (
            True,
            False,
        )
