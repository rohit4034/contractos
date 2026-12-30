# DeepEval 4.3.7 — deterministic exact-match metric, no LLM key needed for CI smoke.
from deepeval.metrics import ExactMatchMetric
from deepeval.test_case import LLMTestCase
def test_gate_verdict_wording():
    metric = ExactMatchMetric(threshold=1.0)
    case = LLMTestCase(input="gate verdict", actual_output="pass", expected_output="pass")
    metric.measure(case)
    assert metric.is_successful()
