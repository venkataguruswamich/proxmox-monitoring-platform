import unittest

from proxmox_mon.uid import GRAFANA_UID_MAX_LEN, normalize_host_id, vm_dashboard_uid


class TestUid(unittest.TestCase):
    def test_deterministic_and_length(self):
        u1 = vm_dashboard_uid("EXFSERVPS1", 101)
        u2 = vm_dashboard_uid("exfservps1", 101)
        self.assertEqual(u1, u2)
        self.assertTrue(u1.startswith("pve-vm-"))
        self.assertLessEqual(len(u1), GRAFANA_UID_MAX_LEN)

    def test_different_host_or_vmid_produces_different_uid(self):
        self.assertNotEqual(vm_dashboard_uid("exfservps1", 101), vm_dashboard_uid("exfservps1", 102))
        self.assertNotEqual(vm_dashboard_uid("exfservps1", 101), vm_dashboard_uid("pve-host2", 101))

    def test_invalid_vmid_raises(self):
        for bad in (0, -5, True, "101"):
            with self.assertRaises(ValueError):
                vm_dashboard_uid("exfservps1", bad)  # type: ignore[arg-type]

    def test_invalid_host_id_raises(self):
        for bad in ("", "bad host", "-leading-dash"):
            with self.assertRaises(ValueError):
                normalize_host_id(bad)


if __name__ == "__main__":
    unittest.main()
