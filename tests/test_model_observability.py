import unittest

from my_novel_agent.model_runtime import ContextUsageTracker


class ContextUsageTrackerTests(unittest.TestCase):
    def test_estimate_uses_local_payload_when_no_anchor(self):
        tracker = ContextUsageTracker()
        payload = {
            "system": "SYS",
            "messages": [{"role": "user", "content": "hello world" * 50}],
            "tools": [],
            "max_tokens": 8000,
        }

        estimate = tracker.estimate(payload, model_id="model-a", context_window=200000, max_output_tokens=8000)

        self.assertGreater(estimate["input_estimate"], 0)
        self.assertGreater(estimate["payload_units"], 0)
        self.assertIsNotNone(estimate["used_ratio"])

    def test_estimate_uses_actual_input_tokens_after_response(self):
        tracker = ContextUsageTracker()
        payload = {
            "system": "SYS",
            "messages": [{"role": "user", "content": "hello world" * 50}],
            "tools": [],
            "max_tokens": 8000,
        }

        first = tracker.estimate(payload, model_id="model-a", context_window=200000, max_output_tokens=8000)
        tracker.record_response(
            payload_units=first["payload_units"],
            model_id="model-a",
            usage={"input_tokens": 1234, "output_tokens": 33},
            context_window=200000,
        )

        second = tracker.estimate(payload, model_id="model-a", context_window=200000, max_output_tokens=8000)

        self.assertEqual(1234, second["input_estimate"])

    def test_summary_accumulates_usage_fields(self):
        tracker = ContextUsageTracker()

        tracker.record_response(
            payload_units=100,
            model_id="model-a",
            usage={
                "input_tokens": 1200,
                "output_tokens": 80,
                "cache_creation_input_tokens": 10,
                "cache_read_input_tokens": 20,
            },
            context_window=200000,
        )
        tracker.record_response(
            payload_units=120,
            model_id="model-a",
            usage={
                "input_tokens": 1300,
                "output_tokens": 90,
                "cache_creation_input_tokens": 1,
                "cache_read_input_tokens": 2,
            },
            context_window=200000,
        )

        summary = tracker.summary()

        self.assertEqual(2, summary["request_count"])
        self.assertEqual(2500, summary["input_tokens"])
        self.assertEqual(170, summary["output_tokens"])
        self.assertEqual(11, summary["cache_creation_input_tokens"])
        self.assertEqual(22, summary["cache_read_input_tokens"])
        # last_context_input_tokens 含缓存：input 1300 + cache_read 2 + cache_creation 1
        self.assertEqual(1303, summary["last_context_input_tokens"])


if __name__ == "__main__":
    unittest.main()
