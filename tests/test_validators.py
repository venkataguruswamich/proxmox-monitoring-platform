import unittest

from proxmox_mon.validators import (
    validate_address,
    validate_api_endpoint,
    validate_env_name,
    validate_node_name,
    validate_port,
)


class TestValidators(unittest.TestCase):
    def test_valid_addresses(self):
        for good in ("192.168.10.6", "::1", "exfservps1", "pve-01.internal.example"):
            self.assertEqual(validate_address(good), good)

    def test_invalid_addresses(self):
        long_label = "a" * 64 + ".example"
        long_name = ".".join(["a" * 50] * 6)
        for bad in ("", "...", "a..b", "host-.example", "-host.example", "bad.", long_label, long_name, "bad host"):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                validate_address(bad)

    def test_validate_port(self):
        self.assertEqual(validate_port(8006), 8006)
        for bad in (True, False, "8006", "notaport", 8006.0, 0, -1, 65536):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                validate_port(bad)

    def test_validate_env_name(self):
        self.assertEqual(validate_env_name("PVE_HOST1_TOKEN_VALUE"), "PVE_HOST1_TOKEN_VALUE")
        for bad in ("", "lower", "1ABC", "A-B", "A B"):
            with self.assertRaises(ValueError):
                validate_env_name(bad)

    def test_validate_node_name(self):
        self.assertEqual(validate_node_name("EXFSERVPS1"), "EXFSERVPS1")
        for bad in ("", "../etc", "node/sub", "node?x=1", "..", "-node"):
            with self.assertRaises(ValueError):
                validate_node_name(bad)

    def test_validate_api_endpoint(self):
        self.assertEqual(validate_api_endpoint("/nodes/EXFSERVPS1/qemu"), "/nodes/EXFSERVPS1/qemu")
        for bad in (
            "",
            "nodes",
            "/nodes/../../etc/passwd",
            "/nodes/a//b",
            "/nodes/a?foo=1",
            "/nodes/a#frag",
            "https://evil.example/api",
            "/nodes/a\\b",
        ):
            with self.assertRaises(ValueError, msg=f"Should reject {bad!r}"):
                validate_api_endpoint(bad)


if __name__ == "__main__":
    unittest.main()
