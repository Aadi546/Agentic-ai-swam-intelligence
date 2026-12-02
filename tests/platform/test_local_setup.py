import shutil

from dotenv import dotenv_values

from src.repair.demo import toggle
from src.repair.local_setup import configure


def test_local_setup_preserves_credentials_and_token(tmp_path):
    (tmp_path / ".env").write_text("GEMINI_API_KEY=existing-value\n")
    configure(tmp_path)
    first = dotenv_values(tmp_path / ".env")
    configure(tmp_path)
    second = dotenv_values(tmp_path / ".env")
    assert first == second
    assert second["GEMINI_API_KEY"] == "existing-value"
    assert len(second["REPAIR_API_TOKEN"]) >= 32


def test_demo_fault_is_reversible_without_changing_tests(tmp_path):
    from pathlib import Path
    project = Path(__file__).resolve().parents[2]
    for language in ("python", "node"):
        demo = tmp_path / language
        shutil.copytree(project / "demos" / f"{language}-service", demo)
        before = {p.relative_to(demo).as_posix(): p.read_bytes() for p in demo.rglob("*") if p.is_file()}
        toggle(language, demo, True)
        toggle(language, demo, False)
        after = {p.relative_to(demo).as_posix(): p.read_bytes() for p in demo.rglob("*") if p.is_file()}
        assert before == after
