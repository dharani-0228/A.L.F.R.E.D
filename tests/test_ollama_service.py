import errno
import unittest
import urllib.error
from unittest.mock import patch, MagicMock

from ai_engine import ollama_service as service


class OllamaServiceTests(unittest.TestCase):
    @patch.object(service, "_ready", return_value=True)
    @patch.object(service.subprocess, "Popen")
    def test_existing_server_is_not_started_again(self, popen, ready):
        error = urllib.error.URLError(ConnectionRefusedError(errno.ECONNREFUSED, "refused"))
        self.assertTrue(service.start_ollama_after_connection_error(error))
        popen.assert_not_called()

    @patch.object(service, "_ready")
    @patch.object(service.shutil, "which", return_value="ollama")
    @patch.object(service.subprocess, "Popen")
    def test_start_and_wait(self, popen, which, ready):
        ready.side_effect = [False, True]
        popen.return_value.poll.return_value = None
        with patch.object(service, "_process", None):
            error = urllib.error.URLError(ConnectionRefusedError(errno.ECONNREFUSED, "refused"))
            self.assertTrue(service.start_ollama_after_connection_error(error))
        self.assertEqual(popen.call_args.args[0], ["ollama", "serve"])

    @patch.object(service.subprocess, "Popen")
    def test_other_errors_do_not_start_server(self, popen):
        error = urllib.error.HTTPError("http://localhost:11434", 404, "not found", {}, None)
        self.assertFalse(service.start_ollama_after_connection_error(error))
        popen.assert_not_called()

    @patch.object(service, "_ready", return_value=False)
    @patch.object(service.shutil, "which", return_value=None)
    def test_missing_executable(self, which, ready):
        with patch.object(service, "_process", None):
            error = urllib.error.URLError(ConnectionRefusedError(errno.ECONNREFUSED, "refused"))
            self.assertFalse(service.start_ollama_after_connection_error(error))


if __name__ == "__main__":
    unittest.main()
