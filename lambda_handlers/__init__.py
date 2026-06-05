"""AWS Lambda entrypoints for Business Service trigger types.

Each file in this package is one AWS event doorway:
- `http.py` wraps the FastAPI app with Mangum for API Gateway traffic.
- `chat_cleanup.py` handles EventBridge cleanup ticks.
- `legal_order_pdf_worker.py` handles Legal order PDF SQS messages.
- `legal_matter_ai_summary_worker.py` handles Legal matter AI summary SQS messages.
- `legal_obligation_review_worker.py` handles Legal obligation review SQS messages.

Keep handlers tiny. They translate AWS events into service calls and normalized
responses; shared product behavior belongs in services so local FastAPI and
Lambda runtimes stay aligned.
"""
