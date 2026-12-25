"""One exiftool kept running (-stay_open), fed batches of files: starting
exiftool costs about 0.3 s, more than reading a photo's tags."""

import json
import os
import subprocess
import tempfile


class ExifTool:
    def __init__(self, executable="exiftool"):
        self._errors = tempfile.TemporaryFile()
        self._process = subprocess.Popen(
            [executable, "-stay_open", "True", "-@", "-", "-common_args", "-charset", "filename=utf8", "-j", "-n"],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self._errors)

    def run(self, args):
        """exiftool's JSON for one command: a list with one object per file."""
        lines = [*args, "-execute"]
        if any("\n" in arg for arg in lines):
            raise ValueError("an argument holds a line break")
        self._process.stdin.write(("\n".join(lines) + "\n").encode())
        self._process.stdin.flush()
        output = bytearray()
        while True:
            line = self._process.stdout.readline()
            if not line:
                raise RuntimeError("exiftool stopped")
            if line.rstrip(b"\r\n") == b"{ready}":
                break
            output += line
        text = output.decode("utf-8", "replace").strip()
        return json.loads(text) if text else []

    def close(self):
        if self._process.poll() is None:
            try:
                self._process.stdin.write(b"-stay_open\nFalse\n")
                self._process.stdin.flush()
                self._process.wait(timeout=10)
            except (OSError, subprocess.TimeoutExpired):
                self._process.kill()
                self._process.wait()
        for stream in (self._process.stdin, self._process.stdout):
            stream.close()
        self._errors.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def by_path(results, root):
    """{relative path: tags} from exiftool's list."""
    return {os.path.relpath(item["SourceFile"], root): item for item in results if "SourceFile" in item}
