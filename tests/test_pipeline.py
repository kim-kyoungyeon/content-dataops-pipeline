"""Tests for pipeline and metrics modules."""

from pathlib import Path

import pandas as pd
import pytest

from src import pipeline as pipeline_module
from src.pipeline import (
    Pipeline,
    PipelineConfig,
    PipelineResult,
    StageResult,
)
from src.metrics import (
    MetricsCollector,
    MetricsSnapshot,
)


class TestPipelineConfig:
    """Tests for PipelineConfig."""

    def test_defaults(self):
        config = PipelineConfig(input_file="test.xlsx")

        assert config.input_file == "test.xlsx"
        assert config.output_dir == "output"
        assert config.run_standardize is True
        assert config.run_flag is True
        assert config.run_autofill is True

    def test_custom(self):
        config = PipelineConfig(
            input_file="test.xlsx",
            output_dir="custom_output",
            run_autofill=False,
            item_range_start="4-1",
            item_range_end="5-2"
        )

        assert config.output_dir == "custom_output"
        assert config.run_autofill is False
        assert config.item_range_start == "4-1"


class TestStageResult:
    """Tests for StageResult."""

    def test_creation(self):
        result = StageResult(
            name="load",
            success=True,
            duration_ms=100.5,
            input_rows=0,
            output_rows=1000,
            stats={"file": "test.xlsx"}
        )

        assert result.name == "load"
        assert result.success is True
        assert result.duration_ms == 100.5


class TestPipelineResult:
    """Tests for PipelineResult."""

    def test_to_dict(self):
        from datetime import datetime

        result = PipelineResult(
            success=True,
            start_time=datetime.now(),
            end_time=datetime.now(),
            total_duration_ms=500.0,
            stages=[],
            final_stats={"total_rows": 100},
            output_files=["output.xlsx"]
        )

        d = result.to_dict()

        assert d["success"] is True
        assert "start_time" in d
        assert d["final_stats"]["total_rows"] == 100


class TestMetricsCollector:
    """Tests for MetricsCollector."""

    def test_increment_runs(self):
        collector = MetricsCollector(use_prometheus=False)

        collector.increment_runs(success=True)
        collector.increment_runs(success=False)

        snapshot = collector.get_snapshot()
        assert snapshot.pipeline_runs_total == 2
        assert snapshot.pipeline_runs_success == 1
        assert snapshot.pipeline_runs_failed == 1

    def test_add_rows(self):
        collector = MetricsCollector(use_prometheus=False)

        collector.add_rows_processed(100)
        collector.add_rows_processed(50)

        snapshot = collector.get_snapshot()
        assert snapshot.rows_processed_total == 150

    def test_add_flags(self):
        collector = MetricsCollector(use_prometheus=False)

        collector.add_flags_generated("EMPTY_DE", 10)
        collector.add_flags_generated("WEAK_E", 5)

        snapshot = collector.get_snapshot()
        assert snapshot.flags_generated_total == 15

    def test_stage_timing(self):
        import time
        collector = MetricsCollector(use_prometheus=False)

        collector.start_stage("load")
        time.sleep(0.1)
        collector.end_stage("load")

        snapshot = collector.get_snapshot()
        assert "load" in snapshot.stage_duration_seconds
        assert snapshot.stage_duration_seconds["load"] >= 0.1

    def test_reset(self):
        collector = MetricsCollector(use_prometheus=False)

        collector.increment_runs(success=True)
        collector.add_rows_processed(100)
        collector.reset()

        snapshot = collector.get_snapshot()
        assert snapshot.pipeline_runs_total == 0
        assert snapshot.rows_processed_total == 0


class TestMetricsSnapshot:
    """Tests for MetricsSnapshot."""

    def test_to_dict(self):
        snapshot = MetricsSnapshot(
            pipeline_runs_total=10,
            rows_processed_total=1000
        )

        d = snapshot.to_dict()

        assert d["pipeline_runs_total"] == 10
        assert d["rows_processed_total"] == 1000
        assert "timestamp" in d


class TestTimedStageDecorator:
    """Tests for timed_stage decorator."""

    def test_decorator(self):
        import time

        # Create fresh collector
        collector = MetricsCollector(use_prometheus=False)

        collector.start_stage("test_stage")
        time.sleep(0.05)
        collector.end_stage("test_stage")

        snapshot = collector.get_snapshot()
        assert "test_stage" in snapshot.stage_duration_seconds


class TestPipelineRowCounts:
    """Verify row counts recorded and passed between pipeline stages."""

    @pytest.fixture
    def sample(self):
        root = Path(__file__).resolve().parent.parent
        return pd.read_excel(root / "sample_data" / "sample_input.xlsx")

    @staticmethod
    def run_frame(tmp_path, frame, **kwargs):
        source = tmp_path / "input.xlsx"
        frame.to_excel(source, index=False)
        return Pipeline(PipelineConfig(
            input_file=str(source),
            output_dir=str(tmp_path / "output"),
            **kwargs,
        )).run()

    @staticmethod
    def assert_success(result, expected_items, filtered):
        assert result.success is True, [(s.name, s.error) for s in result.stages]
        count = len(expected_items)
        downstream = ["standardize", "autofill", "flag", "export"]
        names = ["load"] + (["filter"] if filtered else []) + downstream
        assert [s.name for s in result.stages] == names
        assert all(s.success for s in result.stages)

        stages = {s.name: s for s in result.stages}
        assert stages["load"].input_rows == 0
        for name in downstream:
            assert stages[name].input_rows == count, name
        for name in ["standardize", "autofill", "export"]:
            assert stages[name].output_rows == count, name

        assert result.final_stats["total_rows"] == count
        final = [p for p in result.output_files if "_final_" in Path(p).name]
        assert len(final) == 1
        exported = pd.read_excel(final[0])
        assert exported["항목명"].tolist() == expected_items
        return stages

    @pytest.mark.parametrize("count", [0, 1, 3, 7])
    def test_unfiltered_row_counts(self, tmp_path, sample, count):
        frame = sample.iloc[:count]
        result = self.run_frame(tmp_path, frame)
        stages = self.assert_success(result, frame["항목명"].tolist(), filtered=False)
        assert stages["load"].output_rows == count

    @pytest.mark.parametrize(
        "loaded,start,end,selected",
        [
            (5, "1-2", "1-3", [1, 2]),
            (10, "1-5", "1-5", [4, 9]),
            (3, "1-1", "1-5", [0, 1, 2]),
            (5, "8-1", "8-2", []),
            (5, "1-5", "1-1", []),
        ],
        ids=["narrow", "inclusive-single", "all", "no-match", "reversed"],
    )
    def test_filtered_row_counts(self, tmp_path, sample, loaded, start, end, selected):
        frame = sample.iloc[:loaded]
        result = self.run_frame(
            tmp_path, frame, item_range_start=start, item_range_end=end
        )
        expected = frame.iloc[selected]["항목명"].tolist()
        stages = self.assert_success(result, expected, filtered=True)
        assert stages["load"].output_rows == loaded
        assert stages["filter"].input_rows == loaded
        assert stages["filter"].output_rows == len(selected)
        assert stages["standardize"].input_rows == len(selected)

    def test_filter_on_empty_input(self, tmp_path, sample):
        result = self.run_frame(
            tmp_path, sample.iloc[:0],
            item_range_start="1-1", item_range_end="1-3",
        )
        assert result.success is True
        assert [s.name for s in result.stages] == [
            "load", "filter", "standardize", "autofill", "flag", "export"
        ]
        assert all(s.success for s in result.stages)
        assert all(s.input_rows == 0 and s.output_rows == 0 for s in result.stages)
        assert result.final_stats["total_rows"] == 0

    @pytest.mark.parametrize("item_range", [None, ("1-2", "1-3"), ("8-1", "8-2")])
    def test_export_receives_count_when_optional_stages_disabled(
        self, tmp_path, sample, item_range
    ):
        kwargs = {}
        expected = 5
        if item_range:
            kwargs = {"item_range_start": item_range[0], "item_range_end": item_range[1]}
            expected = 2 if item_range[0] == "1-2" else 0
        result = self.run_frame(
            tmp_path, sample.iloc[:5],
            run_standardize=False, run_autofill=False, run_flag=False,
            **kwargs,
        )
        assert result.success is True
        assert result.stages[-1].name == "export"
        assert result.stages[-1].input_rows == expected
        assert result.stages[-1].output_rows == expected

    @staticmethod
    def assert_failure(result, tmp_path, failed_stage):
        assert isinstance(result, PipelineResult)
        assert result.success is False
        expected = ["load"] if failed_stage == "load" else ["load", "filter"]
        assert [s.name for s in result.stages] == expected
        failed = result.stages[-1]
        assert failed.success is False
        assert failed.error
        assert failed.output_rows == 0
        assert result.output_files == []
        assert list((tmp_path / "output").iterdir()) == []
        return failed

    @pytest.mark.parametrize("kind", ["missing", "corrupt", "empty-file"])
    def test_load_failure_stops_pipeline(self, tmp_path, kind):
        source = tmp_path / "input.xlsx"
        if kind == "corrupt":
            source.write_bytes(b"this is not an Excel workbook")
        elif kind == "empty-file":
            source.write_bytes(b"")
        result = Pipeline(PipelineConfig(
            input_file=str(source),
            output_dir=str(tmp_path / "output"),
            item_range_start="1-1",
            item_range_end="1-3",
        )).run()
        failed = self.assert_failure(result, tmp_path, "load")
        assert failed.input_rows == 0

    def test_filter_exception_stops_pipeline(self, tmp_path, sample, monkeypatch):
        def fail_filter(*args, **kwargs):
            raise ValueError("simulated filter failure")

        monkeypatch.setattr(pipeline_module, "filter_by_item_range", fail_filter)
        result = self.run_frame(
            tmp_path, sample.iloc[:3],
            item_range_start="1-1", item_range_end="1-2",
        )
        failed = self.assert_failure(result, tmp_path, "filter")
        assert failed.input_rows == 3
        assert failed.error == "simulated filter failure"

    def test_filter_missing_item_column_stops_pipeline(self, tmp_path, sample):
        frame = sample.iloc[:3].drop(columns=["항목명"])
        result = self.run_frame(
            tmp_path, frame, item_range_start="1-1", item_range_end="1-2"
        )
        failed = self.assert_failure(result, tmp_path, "filter")
        assert result.stages[0].success is True
        assert result.stages[0].output_rows == 3
        assert failed.input_rows == 3
