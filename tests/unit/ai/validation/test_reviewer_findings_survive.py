"""
Unit tests: a fault the reviewer found reaches the builder (#1167).

In a paid test on 2026-12-26 the reviewer (``claude-haiku-4-5``) found a
planted fault in three of its answers and explained it rightly. Marcus threw
all three away as invented: it had not read the ``QUOTE:`` line, so it
compared the suggested fix with the code, and with the first cited line only.
"""

from datetime import datetime
from unittest.mock import patch

import pytest

from src.ai.validation.validation_models import (
    SourceFile,
    ValidationResult,
    WorkEvidence,
)
from src.ai.validation.work_analyzer import WorkAnalyzer

pytestmark = pytest.mark.unit

CODE = '''class TodoList:
    def complete(self, item_id):
        """Mark one item complete; return it and whether it changed."""
        item = self._find(item_id)
        if item["completed"]:
            return item, False
        done = {**item, "completed": True}
        self._commit([done if i["id"] == item_id else i for i in self.items])
        return done, True

    def delete(self, item_id):
        item = self._find(item_id)
        return item
'''
FIX = '`done = {**item, "completed": True, "updated_at": now()}`'


def _answer(quote: str, where: str = "todo.py:2-9") -> str:
    """One fault, written as the reviewer wrote it, then a criterion that is met."""
    return f"""CRITERION 1
❌ CRITERION 1: Marking an item complete updates updated_at.
   SEVERITY: CRITICAL
   EVIDENCE: {where}
   QUOTE: {quote if "```" in quote else f"`{quote}`"}
   EXPLANATION: The code keeps the old updated_at value.
   REMEDIATION: Change line 7 to: {FIX}

✅ CRITERION 2: The delete operation removes an item.
   VERIFIED in todo.py:11-13

VALIDATION RESULT: FAIL
"""


class TestAFoundFaultSurvives:
    """The answer is read and checked against the code as it was meant."""

    @pytest.fixture
    def analyzer(self) -> WorkAnalyzer:
        """A reviewer with no model."""
        with patch("src.ai.validation.work_analyzer.LLMAbstraction"):
            return WorkAnalyzer()

    def _review(self, analyzer: WorkAnalyzer, answer: str) -> ValidationResult:
        """Read one answer and check its citations against ``CODE``."""
        source = SourceFile(
            path="/p/todo.py",
            relative_path="todo.py",
            size_bytes=len(CODE),
            content=CODE,
            has_placeholders=False,
            extension=".py",
            modified_time=datetime(2026, 12, 26),
        )
        evidence = WorkEvidence(
            source_files=[source],
            design_artifacts=[],
            decisions=[],
            project_root="/p",
        )
        return analyzer._verify_citations(
            analyzer._parse_validation_response(answer), evidence
        )

    @pytest.mark.parametrize(
        "quote",
        [
            # One line, further down than the first line cited.
            'done = {**item, "completed": True}',
            # Several lines, as the model quoted them, indented its own way.
            'done = {**item, "completed": True}\n'
            '        self._commit([done if i["id"] == item_id else i for i in'
            " self.items])",
            # The whole function, with lines left out.
            "def complete(self, item_id):\n        ...\n        return done, True",
            # In a fence that names its language.
            "\n```python\nreturn done, True\n```\n",
            # Copied with the line numbers the prompt shows.
            '      7:         done = {**item, "completed": True}',
        ],
    )
    def test_a_quote_found_in_the_cited_file_is_kept(
        self, analyzer: WorkAnalyzer, quote: str
    ) -> None:
        """What counts is that the code says so, not on which line."""
        result = self._review(analyzer, _answer(quote))

        assert (result.passed, len(result.issues)) == (False, 1)

    @pytest.mark.parametrize(
        "quote",
        ['done = {**item, "completed": False}', "raise PermissionError(item_id)"],
    )
    def test_an_invented_quote_is_still_dropped(
        self, analyzer: WorkAnalyzer, quote: str
    ) -> None:
        """Code that is nowhere in the file proves nothing."""
        assert self._review(analyzer, _answer(quote)).passed is True

    def test_one_invented_line_spoils_a_quote(self, analyzer: WorkAnalyzer) -> None:
        """A real line cannot carry an invented one through."""
        quote = 'done = {**item, "completed": True}\n        launch_missiles()'

        assert self._review(analyzer, _answer(quote)).passed is True

    def test_the_fix_is_not_taken_for_the_quote(self, analyzer: WorkAnalyzer) -> None:
        """Suggested code is by nature not in the file yet."""
        answer = _answer("x").replace("   QUOTE: `x`\n", "")

        assert self._review(analyzer, answer).passed is False

    def test_a_heading_ends_the_quote(self, analyzer: WorkAnalyzer) -> None:
        """A comment in the quoted code does not, a heading does."""
        code = CODE.replace(
            "        return done, True", "        # done\n        return 1"
        )
        answer = """❌ CRITERION 1: x
   EVIDENCE: todo.py:7
   QUOTE:
        # done
        return 1

### Remediation
Write updated_at.

VALIDATION RESULT: FAIL"""
        with patch.dict(globals(), CODE=code):
            issue = self._review(analyzer, answer).issues[0]

        assert (issue.remediation, "# done" in issue.evidence) == (
            "Write updated_at.",
            True,
        )

    def test_the_builder_is_told_why(self, analyzer: WorkAnalyzer) -> None:
        """The quote and the explanation go back with the card."""
        issue = self._review(analyzer, _answer("item = self._find(item_id)")).issues[0]

        assert (
            "item = self._find(item_id)" in issue.evidence
            and "keeps the old updated_at" in issue.evidence
            and "delete operation" not in issue.evidence
        )

    def test_a_fault_outweighs_a_pass_line(self, analyzer: WorkAnalyzer) -> None:
        """A model that contradicts itself has still found the fault."""
        answer = _answer('done = {**item, "completed": True}').replace(
            "RESULT: FAIL", "RESULT: PASS"
        )

        assert self._review(analyzer, answer).passed is False


class TestWhichFileIsMeant:
    """A fault is held against the file it names, and not another like it."""

    FILES = {
        "archive/calc.py": "return a - b",
        "calc.py": "return a + b",
        "mycalc.py": "return a * b",
        "app/(shop)/page.tsx": "return <Cart />",
        "app/admin/page.tsx": "return <Admin />",
        "src/calc math.py": "return a ** b",
        "math.py": "",
    }

    @pytest.fixture
    def analyzer(self) -> WorkAnalyzer:
        """A reviewer with no model."""
        with patch("src.ai.validation.work_analyzer.LLMAbstraction"):
            return WorkAnalyzer()

    @pytest.mark.parametrize(
        ("cited", "quote", "kept"),
        [
            ("calc.py", "return a + b", True),
            ("./calc.py", "return a + b", True),
            ("calc.py", "return a - b", False),
            ("calc.py", "return a * b", False),
            ("archive/calc.py", "return a - b", True),
            ("app/(shop)/page.tsx", "return <Cart />", True),
            ("page.tsx", "return <Admin />", True),
            ("page.tsx", "return <Nothing />", False),
            ("alc.py", "return a + b", False),
            ("src/calc math.py", "return a ** b", True),
            ("calc math.py", "return a ** b", True),
            ("other/calc.py", "return a + b", False),
        ],
    )
    def test_the_quote_is_looked_up_there(
        self, analyzer: WorkAnalyzer, cited: str, quote: str, kept: bool
    ) -> None:
        """The whole path wins; a bare name can be any file of that name."""

        result = analyzer._verify_citations(
            analyzer._parse_validation_response(_answer(quote, f"{cited}:1")),
            self._evidence(),
        )

        assert len(result.issues) == int(kept)

    @pytest.mark.parametrize(
        ("cited", "kept"), [("math.py", True), ("calc math.py", False)]
    )
    def test_an_empty_file_is_the_one_named(
        self, analyzer: WorkAnalyzer, cited: str, kept: bool
    ) -> None:
        """``STRUCTURAL`` says that a file holds nothing, and is checked."""
        answer = f"❌ CRITERION 1: x\n   EVIDENCE: {cited}:STRUCTURAL\n"

        result = analyzer._verify_citations(
            analyzer._parse_validation_response(answer), self._evidence()
        )

        assert len(result.issues) == int(kept)

    def _evidence(self) -> WorkEvidence:
        """The files, as the reviewer has read them."""
        return WorkEvidence(
            source_files=[
                SourceFile(
                    path=f"/p/{name}",
                    relative_path=name,
                    size_bytes=len(text),
                    content=text,
                    has_placeholders=False,
                    extension=".py",
                    modified_time=datetime(2026, 12, 26),
                )
                for name, text in self.FILES.items()
            ],
            design_artifacts=[],
            decisions=[],
            project_root="/p",
        )


class TestTheVerdictComesLast:
    """The prompt asks for the examination first and the verdict after it."""

    @pytest.fixture
    def analyzer(self) -> WorkAnalyzer:
        """A reviewer with no model."""
        with patch("src.ai.validation.work_analyzer.LLMAbstraction"):
            return WorkAnalyzer()

    def test_the_last_verdict_counts(self, analyzer: WorkAnalyzer) -> None:
        """A first guess is overruled by what the examination ended with."""
        answer = "VALIDATION RESULT: PASS\n...\n**VALIDATION RESULT: FAIL**"

        assert analyzer._parse_text_response(answer).passed is False

    def test_the_prompt_asks_for_the_result_after_the_criteria(
        self, analyzer: WorkAnalyzer
    ) -> None:
        """Every one of 21 answers opened with PASS when it was asked first."""
        from types import SimpleNamespace

        task = SimpleNamespace(
            name="T",
            description="D",
            completion_criteria=["one"],
            acceptance_criteria=[],
        )
        evidence = WorkEvidence(
            source_files=[], design_artifacts=[], decisions=[], project_root="/p"
        )

        prompt = analyzer._build_validation_prompt(task, evidence)

        assert (
            prompt.index("CODE:")
            < prompt.index("❌ CRITERION N")
            < prompt.index("VALIDATION RESULT: PASS or FAIL")
        )
