import subprocess
from unittest.mock import Mock, patch

import pytest

from mutahunter.core.controller import MutationTestController
from mutahunter.core.entities.config import MutationTestControllerConfig
from mutahunter.core.runner import MutantTestRunner


def completed(returncode):
    return subprocess.CompletedProcess(
        args="pytest", returncode=returncode, stdout="", stderr=""
    )


@pytest.fixture
def config():
    return MutationTestControllerConfig(
        model="dummy-model",
        api_base="",
        test_command="pytest",
        exclude_files=[],
        source_path="app.py",
        test_path="test_app.py",
    )


@pytest.fixture
def controller(config):
    router = Mock(total_cost=0.0)
    file_handler = Mock()
    file_handler.prepare_mutant_file.return_value = "logs/_latest/mutants/m_app.py"
    return MutationTestController(
        config=config,
        analyzer=Mock(),
        test_runner=Mock(),
        router=router,
        engine=Mock(),
        mutant_report=Mock(),
        file_handler=file_handler,
        prompt=Mock(),
    )


def mutants(count):
    return [{"line_number": i + 1, "mutated_code": "x"} for i in range(count)]


def test_unexpected_return_code_is_recorded_and_processing_continues(controller):
    controller.test_runner.run_test.side_effect = [completed(2), completed(1)]
    mutations = mutants(2)

    controller.process_mutations(mutations)

    assert mutations[0]["status"] == "UNEXPECTED_TEST_ERROR"
    assert "Return code: 2" in mutations[0]["error_msg"]
    assert mutations[1]["status"] == "KILLED"
    assert controller.unexpected_test_error_mutants == 1
    assert controller.killed_mutants == 1
    assert controller.survived_mutants == 0


def test_timed_out_mutant_does_not_abort_processing(controller):
    controller.test_runner = MutantTestRunner(test_command="pytest")
    mutations = mutants(1)

    with patch.object(MutantTestRunner, "replace_file"), patch.object(
        MutantTestRunner, "revert_file"
    ), patch(
        "mutahunter.core.runner.subprocess.run",
        side_effect=subprocess.TimeoutExpired(cmd="pytest", timeout=30),
    ):
        controller.process_mutations(mutations)

    assert mutations[0]["status"] == "UNEXPECTED_TEST_ERROR"
    assert "TimeoutExpired" in mutations[0]["error_msg"]
    assert controller.unexpected_test_error_mutants == 1


def test_run_reports_zero_coverage_when_no_mutants_are_generated(controller):
    controller.engine.generate.return_value = {"mutants": []}

    controller.run()

    controller.mutant_report.generate_report.assert_called_once()
    kwargs = controller.mutant_report.generate_report.call_args.kwargs
    assert kwargs["mutation_coverage"] == 0.0
    assert kwargs["killed_mutants"] == 0
    assert kwargs["survived_mutants"] == 0


def test_run_reports_when_every_mutant_has_an_unexpected_result(controller):
    controller.engine.generate.return_value = {"mutants": mutants(2)}
    controller.test_runner.run_test.return_value = completed(2)

    controller.run()

    assert controller.unexpected_test_error_mutants == 2
    kwargs = controller.mutant_report.generate_report.call_args.kwargs
    assert kwargs["mutation_coverage"] == 0.0


def test_run_reports_killed_over_killed_plus_survived(controller):
    controller.engine.generate.return_value = {"mutants": mutants(4)}
    controller.test_runner.run_test.side_effect = [
        completed(1),
        completed(0),
        completed(1),
        completed(2),
    ]

    controller.run()

    assert controller.killed_mutants == 2
    assert controller.survived_mutants == 1
    assert controller.unexpected_test_error_mutants == 1
    kwargs = controller.mutant_report.generate_report.call_args.kwargs
    assert kwargs["mutation_coverage"] == pytest.approx(2 / 3)
    assert kwargs["killed_mutants"] == 2
    assert kwargs["survived_mutants"] == 1
