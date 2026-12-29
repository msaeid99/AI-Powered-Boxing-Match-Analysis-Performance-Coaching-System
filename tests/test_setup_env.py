from dotenv import dotenv_values

from scripts import setup_env


def run(tmp_path, monkeypatch, before):
    path = tmp_path / ".env"
    if before is not None:
        path.write_text(before)
    monkeypatch.setattr(setup_env, "ENV_FILE", path)
    setup_env.main()
    return path


def test_keeps_existing_values_and_adds_the_rest(tmp_path, monkeypatch, capsys):
    # like the real file: no line break at the end
    before = "DATABASE_URL=postgresql+psycopg://postgres:dev@localhost:5432/bas\nJWT_SECRET=keepme"
    path = run(tmp_path, monkeypatch, before)
    values = dotenv_values(path)
    assert values["JWT_SECRET"] == "keepme"
    assert values["POSTGRES_PASSWORD"] == "dev"  # same as in DATABASE_URL
    assert len(values["S3_SECRET_KEY"]) == 64
    assert values["S3_SECRET_KEY"] != values["S3_ADMIN_SECRET_KEY"]
    assert values["S3_SECRET_KEY"] not in capsys.readouterr().out

    first = path.read_text()
    setup_env.main()  # running it again changes nothing
    assert path.read_text() == first


def test_creates_a_complete_file_from_nothing(tmp_path, monkeypatch):
    values = dotenv_values(run(tmp_path, monkeypatch, None))
    assert values["POSTGRES_PASSWORD"] in values["DATABASE_URL"]
    assert len(values["JWT_SECRET"]) >= 32


def test_the_worker_gets_its_own_user(tmp_path, monkeypatch):
    values = dotenv_values(run(tmp_path, monkeypatch, None))
    assert "//bas_worker:" in values["WORKER_DATABASE_URL"]
    assert values["POSTGRES_PASSWORD"] not in values["WORKER_DATABASE_URL"]
