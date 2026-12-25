from concurrent.futures import ThreadPoolExecutor

from pvs.paths import save


def test_files_are_written_in_one_step(tmp_path):
    path, text = tmp_path / "new" / "file.json", "x" * 200_000
    save(path, text)

    def write_and_read(_):
        save(path, text)
        return len(path.read_text())
    with ThreadPoolExecutor(8) as pool:
        assert set(pool.map(write_and_read, range(200))) == {len(text)}
    assert [f.name for f in path.parent.iterdir()] == ["file.json"]
