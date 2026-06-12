"""Tests for ML/NN failure handling and the pipeline-structure projection."""

from __future__ import annotations

from healer.agents.detector import FailureKind, classify_failure
from healer.agents.detector.contracts import Severity, Signal, SignalType
from healer.agents.diagnostician import rule_based_diagnosis
from healer.llm.contracts import FixType
from healer.models import Event, EventType, StepStatus
from healer.state_store import StateStore


# --------------------------------------------------------------------------- #
# ML / NN failure classification
# --------------------------------------------------------------------------- #
def test_classify_gpu_oom() -> None:
    assert classify_failure("CUDA out of memory. Tried to allocate 2.0 GiB") is (
        FailureKind.OUT_OF_MEMORY
    )
    assert classify_failure("torch.cuda.OutOfMemoryError") is FailureKind.OUT_OF_MEMORY


def test_classify_context_length() -> None:
    assert classify_failure(
        "This model's maximum context length is 4096 tokens"
    ) is FailureKind.CONTEXT_LENGTH


def test_classify_model_error() -> None:
    assert classify_failure("Loss is NaN at step 100") is FailureKind.MODEL_ERROR
    assert classify_failure("RuntimeError: shape mismatch") is FailureKind.MODEL_ERROR
    assert classify_failure("CUDA error: device-side assert triggered") is (
        FailureKind.MODEL_ERROR
    )


def test_classify_model_not_found() -> None:
    assert classify_failure("model not found: llama-99") is FailureKind.MODEL_NOT_FOUND
    assert classify_failure("failed to load model checkpoint") is (
        FailureKind.MODEL_NOT_FOUND
    )


def test_classify_dependency_and_data() -> None:
    assert classify_failure("ModuleNotFoundError: No module named 'torch'") is (
        FailureKind.DEPENDENCY
    )
    assert classify_failure("corrupted dataset file") is FailureKind.DATA_ERROR


def _sig(kind: FailureKind) -> Signal:
    return Signal(
        run_id="r",
        type=SignalType.STEP_FAILURE,
        severity=Severity.ERROR,
        failure_kind=kind,
        step_name="train",
        message="x",
    )


def test_ml_rules_map_to_sensible_fixes() -> None:
    assert rule_based_diagnosis(_sig(FailureKind.OUT_OF_MEMORY)).fix_type is (
        FixType.FIX_PARAMETER
    )
    assert rule_based_diagnosis(_sig(FailureKind.CONTEXT_LENGTH)).fix_type is (
        FixType.FIX_PARAMETER
    )
    assert rule_based_diagnosis(_sig(FailureKind.MODEL_NOT_FOUND)).fix_type is (
        FixType.REROUTE
    )
    assert rule_based_diagnosis(_sig(FailureKind.MODEL_ERROR)).fix_type is FixType.ESCALATE
    assert rule_based_diagnosis(_sig(FailureKind.DATA_ERROR)).fix_type is FixType.SKIP_STEP


# --------------------------------------------------------------------------- #
# Pipeline structure projection
# --------------------------------------------------------------------------- #
async def test_run_state_carries_ordered_steps(store: StateStore) -> None:
    run_id = "run_struct"
    await store.append_event(
        Event(
            run_id=run_id,
            type=EventType.RUN_CREATED,
            idempotency_key="c",
            payload={
                "pipeline_id": "p",
                "pipeline_name": "train-pipeline",
                "total_steps": 3,
                "steps": ["load_data", "train", "evaluate"],
            },
        )
    )
    await store.append_event(
        Event(
            run_id=run_id,
            type=EventType.STEP_SUCCEEDED,
            step_name="load_data",
            idempotency_key="ok0",
            payload={"step_index": 0},
        )
    )
    state = await store.project_run_state(run_id)
    assert state is not None
    # Full ordered structure is available...
    assert state.steps == ["load_data", "train", "evaluate"]
    # ...with per-step status (succeeded for the first, pending for the rest).
    assert state.step_statuses["load_data"] == StepStatus.SUCCEEDED
    assert state.step_statuses["train"] == StepStatus.PENDING
    assert state.step_statuses["evaluate"] == StepStatus.PENDING
