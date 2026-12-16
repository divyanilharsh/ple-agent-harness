"""PLE harness entrypoint.

The evaluator launches `serve:` from submission.yaml, which runs this file.
It starts the WebSocket server on 0.0.0.0:$PORT and hands each task session
to harness.solve(session).
"""

import harness
import taskbridge

if __name__ == "__main__":
    taskbridge.run(harness.solve)
