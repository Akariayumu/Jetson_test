from factory_test.core.command import CommandRunner


def test_command_runner_captures_output(tmp_path):
    runner = CommandRunner(tmp_path / "commands.log")
    result = runner.run(["python3", "-c", "print('ok')"])
    assert result.returncode == 0
    assert result.stdout.strip() == "ok"
    assert (tmp_path / "commands.log").is_file()


def test_missing_command_is_structured():
    result = CommandRunner().run(["this-command-does-not-exist-factory-test"])
    assert result.returncode == 127
    assert result.stderr


def test_process_group_is_terminated_at_timeout():
    result = CommandRunner().run(
        ["python3", "-c", "import time; print('started', flush=True); time.sleep(10)"],
        timeout=0.1,
        terminate_process_group=True,
    )
    assert result.returncode == 124
    assert result.timed_out is True
    assert result.stdout.count("started") == 1
    assert result.duration < 2
