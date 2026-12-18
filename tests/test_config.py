from software_factory import config


def test_local_build_defaults_to_true(tmp_path):
    path = tmp_path / "factory.toml"
    path.write_text("[run]\nmax_rounds = 3\n", encoding="utf-8")
    cfg = config.load(path=path)
    assert cfg.local_build is True


def test_project_override_can_disable_local_build(tmp_path):
    path = tmp_path / "factory.toml"
    path.write_text(
        '[run]\nlocal_build = true\n\n[projects."owner/repo".run]\nlocal_build = false\n',
        encoding="utf-8",
    )
    cfg = config.load(path=path, project="owner/repo")
    assert cfg.local_build is False


def test_repo_config_can_disable_local_build(tmp_path):
    path = tmp_path / "factory.toml"
    path.write_text("[run]\nlocal_build = true\n", encoding="utf-8")
    repo = tmp_path / "repo"
    (repo / ".factory").mkdir(parents=True)
    (repo / ".factory" / "config.toml").write_text(
        "[run]\nlocal_build = false\n", encoding="utf-8"
    )
    cfg = config.load(path=path, repo=repo)
    assert cfg.local_build is False


def test_agent_everywhere_is_marked_as_not_buildable_locally():
    cfg = config.load(project="Chris-1995/agent-everywhere")
    assert cfg.local_build is False
