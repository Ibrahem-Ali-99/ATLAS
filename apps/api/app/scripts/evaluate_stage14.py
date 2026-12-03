"""Run the frozen fictional Stage 1.4 planning and calculation evaluation."""

import json

from app.domains.assistant.stage14_evaluation import evaluate_frozen_cases

if __name__ == "__main__":
    print(json.dumps(evaluate_frozen_cases(), indent=2, sort_keys=True))
