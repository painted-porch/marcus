"""
Unit tests for ADR-0013 K2's registration field on ProjectConfig.

K2 (Accepted 2026-11-05): an extension declares, per project, a named
set of task types it serves and, for each, the evidence it requires
and whether checks may be injected. Registration is board state --
part of the project record (``ProjectConfig``), not a server config
file or a callable reference.

Before this field existed, ``ProjectConfig.from_dict`` filtered every
incoming dict to a fixed ``expected_fields`` set and silently dropped
anything outside it, so a registration block in ``options`` would
have vanished on the very next read.
"""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict

import pytest

from src.core.error_framework import InvalidConfigurationError, StateConflictError
from src.core.persistence import FilePersistence, MemoryPersistence, Persistence
from src.core.project_registry import (
    ProjectConfig,
    ProjectRegistry,
    register_sqlite_board,
)

pytestmark = pytest.mark.unit


def _config(**overrides: object) -> ProjectConfig:
    """Build a minimal ProjectConfig, overriding only what a test needs."""
    defaults: Dict[str, Any] = {
        "id": "proj-1",
        "name": "payments-rework",
        "provider": "sqlite",
        "provider_config": {},
        "created_at": datetime(2026, 11, 6, 0, 0, tzinfo=timezone.utc),
        "last_used": datetime(2026, 11, 6, 0, 0, tzinfo=timezone.utc),
    }
    defaults.update(overrides)
    return ProjectConfig(**defaults)


class TestTaskTypeRegistrationsDefaultsEmpty:
    """A project that registers nothing behaves exactly as before K2."""

    def test_omitting_it_defaults_to_an_empty_dict(self) -> None:
        config = _config()

        assert config.task_type_registrations == {}

    def test_from_dict_on_a_pre_k2_payload_still_constructs(self) -> None:
        """A payload persisted before K2 existed has no such key at all."""
        legacy = {
            "id": "proj-1",
            "name": "payments-rework",
            "provider": "sqlite",
            "provider_config": {},
            "created_at": "2026-11-06T00:00:00+00:00",
            "last_used": "2026-11-06T00:00:00+00:00",
        }

        config = ProjectConfig.from_dict(legacy)

        assert config.task_type_registrations == {}


class TestTaskTypeRegistrationsRoundTrip:
    """The registration survives exactly the persistence path it needs to."""

    def test_to_dict_includes_the_registration(self) -> None:
        config = _config(
            task_type_registrations={
                "verify": {
                    "evidence_schema": {"required": ["verdict"]},
                    "checks_injectable": True,
                }
            }
        )

        data = config.to_dict()

        assert data["task_type_registrations"] == {
            "verify": {
                "evidence_schema": {"required": ["verdict"]},
                "checks_injectable": True,
            }
        }

    def test_from_dict_of_to_dict_round_trips_the_registration(self) -> None:
        """This is the exact gap K2 found: from_dict used to drop any key
        outside its hardcoded expected_fields set, so a registration
        written via to_dict would vanish on the very next read."""
        original = _config(
            task_type_registrations={
                "verify": {
                    "evidence_schema": {"required": ["verdict"]},
                    "checks_injectable": True,
                },
                "synthesize": {
                    "evidence_schema": {"required": ["summary"]},
                    "checks_injectable": False,
                },
            }
        )

        restored = ProjectConfig.from_dict(original.to_dict())

        assert restored.task_type_registrations == original.task_type_registrations

    def test_two_different_projects_keep_independent_registrations(self) -> None:
        """No shared mutable default -- a classic dataclass pitfall that
        would make every project's registration the same dict object."""
        a = _config(id="proj-a")
        b = _config(id="proj-b")

        a.task_type_registrations["verify"] = {"evidence_schema": {}}

        assert b.task_type_registrations == {}


def _registry() -> ProjectRegistry:
    """Build a ProjectRegistry over an in-memory backend."""
    return ProjectRegistry(Persistence(MemoryPersistence()))


class TestGetActiveProjectSync:
    """Issue #830: a synchronous cache read for callers that cannot await.

    ``eligibility.py`` runs inside the synchronous assignment path and
    needs the active project's registration without awaiting the
    registry's normal I/O path.
    """

    @pytest.mark.asyncio
    async def test_returns_the_active_project_once_loaded(self) -> None:
        registry = _registry()
        config = _config()
        await registry.add_project(config)

        active = registry.get_active_project_sync()

        assert active is not None
        assert active.id == config.id

    def test_returns_none_before_any_project_is_active(self) -> None:
        registry = _registry()

        assert registry.get_active_project_sync() is None

    @pytest.mark.asyncio
    async def test_matches_the_async_accessor(self) -> None:
        registry = _registry()
        config = _config()
        await registry.add_project(config)

        assert registry.get_active_project_sync() == await registry.get_active_project()


class TestRegisterSqliteBoard:
    """Issue #741 step 2: the sanctioned path for registering a board

    that was seeded directly through a kanban provider, bypassing
    Marcus's own project-creation pipeline. Callers get back the
    registry project id BEFORE seeding, so tasks can be created with
    their final, registry-prefixed ids and no seeder-side rewrite is
    ever needed.
    """

    @pytest.fixture
    def registry(self, tmp_path: Path) -> Any:
        """File-backed registry in a temporary directory."""
        backend = FilePersistence(storage_dir=tmp_path / "state")
        return ProjectRegistry(persistence=Persistence(backend=backend))

    @pytest.mark.asyncio
    async def test_registers_the_board_under_its_real_name(
        self, tmp_path: Path, registry: Any
    ) -> None:
        db = tmp_path / "kanban.db"

        project_id = await register_sqlite_board(
            "my-board", str(db), name="my-board", tags=[], registry=registry
        )

        stored = await registry.get_project(project_id)
        assert stored is not None
        assert stored.name == "my-board"
        assert stored.provider == "sqlite"
        assert stored.provider_config["project_name"] == "my-board"
        assert Path(stored.provider_config["db_path"]).is_absolute()
        assert stored.tags == []

    @pytest.mark.asyncio
    async def test_registers_the_name_and_tags_its_caller_gives(
        self, tmp_path: Path, registry: Any
    ) -> None:
        """Issue #1023: no name or tag of the registry's own invention."""
        db = tmp_path / "kanban.db"

        project_id = await register_sqlite_board(
            "my-board", str(db), name="My board", tags=["survey"], registry=registry
        )

        stored = await registry.get_project(project_id)
        assert stored is not None
        assert (stored.name, stored.tags) == ("My board", ["survey"])

    @pytest.mark.asyncio
    async def test_registry_id_matches_the_kanban_project_id(
        self, tmp_path: Path, registry: Any
    ) -> None:
        """GH-306: the kanban project id is the single source of truth,
        not an auto-generated registry UUID, so a task's own
        project_id field (written from this same string) finds this
        project on lookup."""
        db = tmp_path / "kanban.db"

        project_id = await register_sqlite_board(
            "my-board", str(db), name="my-board", tags=[], registry=registry
        )

        assert project_id == "my-board"

    @pytest.mark.asyncio
    async def test_registration_is_idempotent(
        self, tmp_path: Path, registry: Any
    ) -> None:
        db = str(tmp_path / "kanban.db")

        first = await register_sqlite_board(
            "my-board", db, name="my-board", tags=[], registry=registry
        )
        second = await register_sqlite_board(
            "my-board", db, name="my-board", tags=[], registry=registry
        )

        assert first == second
        assert len(await registry.list_projects(provider="sqlite")) == 1

    @pytest.mark.asyncio
    async def test_the_same_project_id_against_a_different_db_is_refused(
        self, tmp_path: Path, registry: Any
    ) -> None:
        first_db = str(tmp_path / "kanban-first.db")
        second_db = str(tmp_path / "kanban-second.db")

        await register_sqlite_board(
            "my-board", first_db, name="my-board", tags=[], registry=registry
        )

        with pytest.raises(StateConflictError):
            await register_sqlite_board(
                "my-board", second_db, name="my-board", tags=[], registry=registry
            )

        stored = await registry.get_project("my-board")
        assert stored is not None
        assert Path(stored.provider_config["db_path"]) == Path(first_db).resolve()

    @pytest.mark.asyncio
    async def test_a_legacy_uuid_record_is_migrated_not_duplicated(
        self, tmp_path: Path, registry: Any
    ) -> None:
        """A board registered by a pre-GH-306 caller carries a
        generated UUID as its registry id, not project_id.
        Re-registering it migrates in place: one record, under
        project_id, with the legacy registrations and active status
        carried over, the UUID record gone."""
        db = str(tmp_path / "kanban.db")
        absolute = str(Path(db).resolve())
        now = datetime.now(timezone.utc)
        legacy_id = "ad71d867-8384-4db7-b125-d84d6d2acf8c"
        legacy = ProjectConfig(
            id=legacy_id,
            name="my-board - Main Board",
            provider="sqlite",
            provider_config={
                "db_path": absolute,
                "project_name": "my-board",
                "attachments_dir": str(Path(absolute).parent / "attachments"),
                "project_id": "my-board",
            },
            created_at=now,
            last_used=now,
            tags=["auto-created", "sqlite", "tow-experiment"],
            task_type_registrations={
                "verify": {"evidence_schema": {"required": ["verdict"]}}
            },
        )
        await registry.add_project(legacy)
        await registry.set_active_project(legacy_id)

        new_id = await register_sqlite_board(
            "my-board", db, name="my-board", tags=[], registry=registry
        )

        assert new_id == "my-board"
        boards = await registry.list_projects(provider="sqlite")
        assert len(boards) == 1
        canonical = boards[0]
        assert canonical.id == "my-board"
        assert canonical.task_type_registrations == {
            "verify": {"evidence_schema": {"required": ["verdict"]}}
        }
        active = await registry.get_active_project()
        assert active is not None
        assert active.id == "my-board"


class TestRegisterSqliteBoardWithADeclaration:
    """Issue #941: a directly seeded board registers its declaration with it.

    The kernel applies card-type rules only to the types a card's project
    declares, so a seeder that writes a board straight to SQLite passes its
    declaration to ``register_sqlite_board`` and it lands on the record,
    whether the board is new, already registered, or registered long ago
    under a generated UUID.
    """

    DECLARATION: Dict[str, Dict[str, Any]] = {
        "find": {"evidence_schema": {"type": "object", "required": []}},
        "verify": {
            "evidence_schema": {"type": "object", "required": []},
            "verifies_task_type": "find",
        },
    }

    @pytest.fixture
    def registry(self, tmp_path: Path) -> Any:
        """File-backed registry in a temporary directory."""
        backend = FilePersistence(storage_dir=tmp_path / "state")
        return ProjectRegistry(persistence=Persistence(backend=backend))

    @pytest.mark.asyncio
    async def test_a_new_board_is_registered_with_its_declaration(
        self, tmp_path: Path, registry: Any
    ) -> None:
        """The declaration is on the record from the first registration."""
        await register_sqlite_board(
            "my-board",
            str(tmp_path / "kanban.db"),
            name="my-board",
            tags=[],
            registry=registry,
            task_type_registrations=self.DECLARATION,
        )

        stored = await registry.get_project("my-board")
        assert stored.task_type_registrations == self.DECLARATION

    @pytest.mark.asyncio
    async def test_a_board_registered_without_one_is_given_it(
        self, tmp_path: Path, registry: Any
    ) -> None:
        """Re-registering with a declaration writes it onto the entry."""
        db = str(tmp_path / "kanban.db")
        await register_sqlite_board(
            "my-board", db, name="my-board", tags=[], registry=registry
        )

        await register_sqlite_board(
            "my-board",
            db,
            name="my-board",
            tags=[],
            registry=registry,
            task_type_registrations=self.DECLARATION,
        )

        stored = await registry.get_project("my-board")
        assert stored.task_type_registrations == self.DECLARATION

    @pytest.mark.asyncio
    async def test_a_legacy_uuid_record_is_migrated_with_the_declaration_given(
        self, tmp_path: Path, registry: Any
    ) -> None:
        """One record under project_id, carrying the declaration, still active."""
        absolute = str((tmp_path / "kanban.db").resolve())
        await registry.add_project(
            ProjectConfig(
                id="",
                name="my-board - Main Board",
                provider="sqlite",
                provider_config={"db_path": absolute, "project_name": "my-board"},
            )
        )

        await register_sqlite_board(
            "my-board",
            absolute,
            name="my-board",
            tags=[],
            registry=registry,
            task_type_registrations=self.DECLARATION,
        )

        boards = await registry.list_projects(provider="sqlite")
        active = await registry.get_active_project()
        assert (
            [b.id for b in boards],
            boards[0].task_type_registrations,
            active.id,
        ) == (["my-board"], self.DECLARATION, "my-board")

    @pytest.mark.asyncio
    async def test_a_malformed_declaration_is_refused_before_anything_is_written(
        self, tmp_path: Path, registry: Any
    ) -> None:
        """The same validator ``create_project`` applies."""
        with pytest.raises(InvalidConfigurationError):
            await register_sqlite_board(
                "my-board",
                str(tmp_path / "kanban.db"),
                name="my-board",
                tags=[],
                registry=registry,
                task_type_registrations={"verify": "not a mapping"},
            )

        assert await registry.list_projects() == []


class TestInjectedChecksAreValidatedAtRegistration:
    """ADR-0013 K4 (issue #847): declarative, kernel-enforced checks.

    ``injected_checks`` is data under the same K2 registration record
    -- never a callable or a command to run (K2's own "dispatch is
    pull, not call" rule) -- naming checks the worker did not author
    but must show evidence for. A project declaring it wrong is a
    configuration error caught at registration, not something that
    silently does nothing or silently runs.
    """

    @pytest.mark.asyncio
    async def test_checks_injectable_false_with_a_nonempty_list_is_rejected(
        self,
    ) -> None:
        registry = _registry()
        config = _config(
            task_type_registrations={
                "verify": {
                    "checks_injectable": False,
                    "injected_checks": [{"name": "cross_check_totals"}],
                }
            }
        )

        with pytest.raises(InvalidConfigurationError):
            await registry.add_project(config)

    @pytest.mark.asyncio
    async def test_checks_injectable_absent_with_a_nonempty_list_is_rejected(
        self,
    ) -> None:
        """Absent is not opted-in; only an explicit ``True`` is."""
        registry = _registry()
        config = _config(
            task_type_registrations={
                "verify": {"injected_checks": [{"name": "cross_check_totals"}]}
            }
        )

        with pytest.raises(InvalidConfigurationError):
            await registry.add_project(config)

    @pytest.mark.asyncio
    async def test_a_check_with_no_name_is_rejected(self) -> None:
        registry = _registry()
        config = _config(
            task_type_registrations={
                "verify": {
                    "checks_injectable": True,
                    "injected_checks": [{"description": "no name given"}],
                }
            }
        )

        with pytest.raises(InvalidConfigurationError):
            await registry.add_project(config)

    @pytest.mark.asyncio
    @pytest.mark.parametrize(
        "bad_name", [123, ["cross_check_totals"], "", None, {"nested": True}]
    )
    async def test_a_non_string_or_empty_name_is_rejected(self, bad_name) -> None:
        """Codex P2: a truthy non-string name (an int, a list) would be
        accepted and persisted today, then blow up at completion time
        instead of producing an evidence rejection --
        ``_apply_typed_evidence_gate`` uses it as a dict key (raises for
        a list) and ``_typed_evidence_rejection`` joins it as a string
        (raises for an int). Every field of a declared record is
        validated where it is declared, not where it is consumed."""
        registry = _registry()
        config = _config(
            task_type_registrations={
                "verify": {
                    "checks_injectable": True,
                    "injected_checks": [{"name": bad_name}],
                }
            }
        )

        with pytest.raises(InvalidConfigurationError):
            await registry.add_project(config)

    @pytest.mark.asyncio
    async def test_a_non_string_description_is_rejected(self) -> None:
        registry = _registry()
        config = _config(
            task_type_registrations={
                "verify": {
                    "checks_injectable": True,
                    "injected_checks": [
                        {"name": "cross_check_totals", "description": 123}
                    ],
                }
            }
        )

        with pytest.raises(InvalidConfigurationError):
            await registry.add_project(config)

    @pytest.mark.asyncio
    async def test_a_check_carrying_a_command_field_is_rejected(self) -> None:
        """K2: dispatch is pull, not call. The data shape must not be
        able to carry anything the kernel could run -- only a name and
        a human-readable description, per K4's acceptance."""
        registry = _registry()
        config = _config(
            task_type_registrations={
                "verify": {
                    "checks_injectable": True,
                    "injected_checks": [
                        {"name": "cross_check_totals", "command": "run_me.sh"}
                    ],
                }
            }
        )

        with pytest.raises(InvalidConfigurationError):
            await registry.add_project(config)

    @pytest.mark.asyncio
    async def test_a_well_formed_declaration_is_accepted(self) -> None:
        registry = _registry()
        config = _config(
            task_type_registrations={
                "verify": {
                    "checks_injectable": True,
                    "injected_checks": [
                        {
                            "name": "cross_check_totals",
                            "description": "Bucket totals sum to the report total",
                        }
                    ],
                }
            }
        )

        project_id = await registry.add_project(config)

        stored = await registry.get_project(project_id)
        assert stored is not None
        assert stored.task_type_registrations["verify"]["injected_checks"] == [
            {
                "name": "cross_check_totals",
                "description": "Bucket totals sum to the report total",
            }
        ]

    @pytest.mark.asyncio
    async def test_an_empty_list_needs_no_checks_injectable_flag(self) -> None:
        """An empty or absent list is simply "nothing declared" -- not
        an error, regardless of the flag."""
        registry = _registry()
        config = _config(task_type_registrations={"verify": {"injected_checks": []}})

        project_id = await registry.add_project(config)

        assert project_id == config.id

    @pytest.mark.asyncio
    async def test_update_project_is_validated_too(self) -> None:
        """Live-check seeding (and any other extension) routinely
        writes a K2 registration through ``update_project`` rather
        than at ``add_project`` time -- it must not be a back door
        around the same validation."""
        registry = _registry()
        config = _config()
        await registry.add_project(config)

        with pytest.raises(InvalidConfigurationError):
            await registry.update_project(
                config.id,
                {
                    "task_type_registrations": {
                        "verify": {
                            "checks_injectable": False,
                            "injected_checks": [{"name": "cross_check_totals"}],
                        }
                    }
                },
            )


class TestRegisterSqliteBoardResolvesLikeTheBoard:
    """A relative ``db_path`` is registered where the board itself opens it.

    ``SQLiteKanban`` resolves a relative path against the Marcus data
    directory (``resolve_data_path``), never the working directory. The
    registry used to resolve the same argument against the working
    directory, so ``add_project`` or a seeder given ``scratch/board.db``
    registered one file while the board wrote another, and opening the
    registered project showed an empty board (Codex P2 on #1041).
    """

    @pytest.fixture
    def registry(self, tmp_path: Path) -> Any:
        """File-backed registry in a temporary directory."""
        backend = FilePersistence(storage_dir=tmp_path / "state")
        return ProjectRegistry(persistence=Persistence(backend=backend))

    @pytest.fixture
    def elsewhere(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
        """A data directory, and a working directory that is not it."""
        data_dir = tmp_path / "data"
        data_dir.mkdir()
        cwd = tmp_path / "cwd"
        cwd.mkdir()
        monkeypatch.setenv("MARCUS_DATA_DIR", str(data_dir))
        monkeypatch.chdir(cwd)
        return data_dir

    @pytest.mark.asyncio
    async def test_a_relative_path_is_registered_where_the_board_opens_it(
        self, elsewhere: Path, registry: Any
    ) -> None:
        """The registered ``db_path`` is the file ``SQLiteKanban`` opens."""
        from src.integrations.providers.sqlite_kanban import SQLiteKanban

        await register_sqlite_board(
            "rel-board",
            "scratch/board.db",
            name="rel-board",
            tags=[],
            registry=registry,
        )

        stored = await registry.get_project("rel-board")
        board = SQLiteKanban({"db_path": "scratch/board.db", "project_id": "rel-board"})
        assert stored.provider_config["db_path"] == str(Path(board.db_path).resolve())

    @pytest.mark.asyncio
    async def test_the_relative_and_absolute_forms_are_one_board(
        self, elsewhere: Path, registry: Any
    ) -> None:
        """Registering the same file by either spelling is the same project."""
        await register_sqlite_board(
            "rel-board",
            "scratch/board.db",
            name="rel-board",
            tags=[],
            registry=registry,
        )

        again = await register_sqlite_board(
            "rel-board",
            str(elsewhere / "scratch" / "board.db"),
            name="rel-board",
            tags=[],
            registry=registry,
        )

        assert again == "rel-board"
