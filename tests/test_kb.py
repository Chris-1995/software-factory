from pathlib import Path

from software_factory.kb.index import KnowledgeBase


class FakeEmbedder:
    """Two dimensions, chosen by text, so the test stays about indexing."""

    def passages(self, texts):
        return [[1.0, 0.0] if "make test" in text else [0.0, 1.0] for text in texts]

    def query(self, text):
        return [1.0, 0.0]

    def release(self):
        return True


CFG = {"max_chars": 200, "overlap_chars": 40, "dim": 2}


def make_base(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    return KnowledgeBase(repo, CFG, FakeEmbedder())


def test_sync_creates_layout(tmp_path):
    base = make_base(tmp_path)
    base.ensure_layout()
    assert (base.root / "README.md").exists()
    assert (base.root / ".gitignore").read_text().strip() == ".index/"


def test_ingest_and_search(tmp_path):
    base = make_base(tmp_path)
    base.ensure_layout()
    (base.root / "build.md").write_text("# Build\n\nRun `make test` before pushing.\n", encoding="utf-8")
    result = base.sync()
    assert result["files"] >= 1
    hits = base.search("how do I run the tests", limit=3)
    assert hits
    assert hits[0].path == "build.md"


def test_read_stays_inside(tmp_path):
    base = make_base(tmp_path)
    base.ensure_layout()
    assert "error" in base.read("../../etc/passwd")


def test_second_sync_is_a_noop(tmp_path):
    base = make_base(tmp_path)
    base.ensure_layout()
    (base.root / "notes.md").write_text("one fact\n", encoding="utf-8")
    assert base.sync()["changed"] is True
    assert base.sync()["changed"] is False
