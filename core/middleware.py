from time import perf_counter
from uuid import uuid4


class RequestContextMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.request_id = uuid4()
        request.started_at = perf_counter()
        response = self.get_response(request)
        response["X-Request-ID"] = str(request.request_id)
        return response

