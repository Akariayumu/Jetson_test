from pathlib import Path

from factory_test.tests.fio import run_file_fio


class NeverCalled:
    def run(self, *args, **kwargs):
        raise AssertionError("fio must not be called")


def test_fio_rejects_raw_device():
    metrics, error, raw = run_file_fio(NeverCalled(), Path("/dev/nvme0n1"), {})
    assert metrics == {}
    assert "raw block" in error
    assert raw == ""


def test_fio_requires_existing_file(tmp_path):
    _, error, _ = run_file_fio(NeverCalled(), tmp_path / "missing.bin", {})
    assert "does not exist" in error


def test_fio_write_requires_opt_in(tmp_path):
    target = tmp_path / "test.bin"
    target.touch()
    _, error, _ = run_file_fio(NeverCalled(), target, {"rw": "write"})
    assert "allow_write" in error

