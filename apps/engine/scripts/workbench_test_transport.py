"""Serve the research router over test-process pipes for the offline browser acceptance check."""
import json
import os
import secrets
import sys

from fastapi.testclient import TestClient


def windows_pipe_loop():
    """Use local IOCP handles for AnyIO's worker-thread wakeups on Windows."""
    import _winapi
    import asyncio
    from asyncio import windows_utils

    class WakeWriter(windows_utils.PipeHandle):
        def send(self, data):
            written, _ = _winapi.WriteFile(self.fileno(), data)
            return written

    class PipeLoop(asyncio.ProactorEventLoop):
        def _make_self_pipe(self):
            reader, writer = windows_utils.pipe(overlapped=(True, False))
            self._ssock = windows_utils.PipeHandle(reader)
            self._csock = WakeWriter(writer)
            self._internal_fds += 1

    return PipeLoop()


def main():
    from flagship_api import app

    token = secrets.token_hex(24)
    os.environ["Q_ENGINE_TOKEN"] = token
    # The fixture uses only research jobs. Omit startup of unrelated account workers.
    options = {"loop_factory": windows_pipe_loop} if sys.platform == "win32" else {}
    client = TestClient(app, headers={"x-q-engine-token": token}, backend_options=options)
    for line in sys.stdin:
        request = json.loads(line)
        try:
            if not request["path"].startswith("/api/evidence/"):
                raise ValueError("Only the evidence router is available in this fixture")
            response = client.request(request["method"], request["path"], content=request.get("body"),
                                      headers={"Content-Type":"application/json"})
            message = dict(status=response.status_code, body=response.text)
        except Exception as exc:
            message = dict(status=500, body=json.dumps({"detail":str(exc)}))
        print(json.dumps(dict(id=request["id"], **message)), flush=True)
    client.close()


if __name__ == "__main__":
    main()
