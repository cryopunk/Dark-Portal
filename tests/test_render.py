import importlib.util
import json
from pathlib import Path
import subprocess
import tempfile
import unittest

REPO = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("render", REPO / "lib/render.py")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class RenderTests(unittest.TestCase):
    def cfg(self, mode="tor", interface="wlan0", gateway="192.168.77.1/24", **kw):
        return module.configuration(mode, interface, gateway, **kw)

    def test_tor_default(self):
        c = self.cfg()
        self.assertEqual(c["network"], "192.168.77.0/24")
        rules = module.firewall(c)
        self.assertIn('udp dport 53 counter redirect to :9053', rules)
        self.assertIn('meta l4proto tcp counter redirect to :9040', rules)
        self.assertIn('tcp dport 53 return', rules)
        self.assertIn('meta nfproto ipv6 counter drop', rules)
        self.assertIn('iifname "wlan0" counter drop', rules)
        self.assertIn('oifname "wlan0" counter drop', rules)
        self.assertNotIn('flush ruleset', rules)
        self.assertNotIn('masquerade', rules)
        self.assertNotIn('ExitNodes', module.torrc(c))

    def test_i2p_only(self):
        c = self.cfg(mode="i2p")
        rules = module.firewall(c)
        self.assertIn('ip daddr 192.168.77.1 tcp dport 4444 counter accept', rules)
        self.assertNotIn('redirect to', rules)
        self.assertNotIn('tcp dport 9040 ct status dnat counter accept', rules)
        i2p = module.i2pd(c)
        self.assertIn('outproxy =\n', i2p)
        self.assertIn('[socksproxy]\nenabled = false', i2p)
        self.assertIn('[reseed]\nverify = true', i2p)

    def test_hybrid(self):
        rules = module.firewall(self.cfg(mode="hybrid"))
        self.assertIn('redirect to :9040', rules)
        self.assertIn('redirect to :9053', rules)
        self.assertIn('tcp dport 4444 counter accept', rules)

    def test_bad_interface_and_network(self):
        for value in ('lo', 'wlan0" drop', 'a/b', 'a\n', 'q' * 16):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.cfg(interface=value)
        for value in ('8.8.8.8/24', '10.192.0.1/24', '192.168.0.0/24',
                      '192.168.0.255/24', '192.168.77.1/32', '::1/128', '192.168.1.1/8'):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.cfg(gateway=value)

    def test_country_policy(self):
        c = self.cfg(allow='us, GB,us', block='RU,CN')
        self.assertEqual(c['allow'], ['GB', 'US'])
        torrc = module.torrc(c)
        self.assertIn('ExitNodes {gb},{us}', torrc)
        self.assertIn('ExcludeExitNodes {cn},{ru}', torrc)
        self.assertIn('GeoIPExcludeUnknown 1', torrc)
        self.assertNotIn('StrictNodes', torrc)
        for codes in ('UK', 'ZZ', 'US\nExitRelay 1', 'US,', '{us}'):
            with self.subTest(value=codes), self.assertRaises(ValueError):
                self.cfg(allow=codes)
        with self.assertRaises(ValueError):
            self.cfg(allow='US', block='us')
        self.assertEqual(self.cfg(allow='none')['allow'], [])

    def test_dhcp_excludes_gateway_and_no_dns(self):
        c = self.cfg('hybrid', gateway='192.168.77.100/24', ap='Dark Portal')
        dhcp = module.dnsmasq(c)
        self.assertIn('port=0', dhcp)
        self.assertIn('dhcp-range=192.168.77.101,192.168.77.254', dhcp)
        self.assertIn('dhcp-option=option:router,192.168.77.100', dhcp)
        self.assertIn('udp sport 68 udp dport 67 counter accept', module.firewall(c))

    def test_ap_profile_uses_private_permissions_and_no_autoconnect(self):
        c = self.cfg(ap='DarkPortal')
        with tempfile.TemporaryDirectory() as d:
            module.render(c, d)
            target = Path(d) / 'test-profile'
            # Local throwaway fixture only; no real password.
            subprocess.run(['python3', str(REPO/'lib/render.py'), 'ap-profile',
                            str(Path(d)/'config.json'), str(target)],
                           input='Fixture1234567890', text=True, check=True)
            self.assertEqual(target.stat().st_mode & 0o777, 0o600)
            s = target.read_text()
            self.assertIn('autoconnect=false', s)
            self.assertIn('method=manual', s)
            self.assertIn('method=disabled', s)
            self.assertIn('ap-isolation=1', s)
            self.assertNotIn('method=shared', s)
            self.assertNotIn('Fixture1234567890', (Path(d)/'config.json').read_text())
            with self.assertRaises(ValueError):
                self.cfg(ap='bad\nssid')

    def test_shell_entrypoint_render(self):
        with tempfile.TemporaryDirectory() as d:
            subprocess.run([str(REPO/'darkportal'), 'render', 'hybrid', 'wlan0', '192.168.77.1/24',
                            d, '--ap', 'DarkPortal', '--allow-exit-countries', 'CA,US'], check=True)
            c = json.loads((Path(d)/'config.json').read_text())
            self.assertEqual(c['mode'], 'hybrid')
            self.assertEqual(c['ap'], 'DarkPortal')
            self.assertEqual(c['allow'], ['CA', 'US'])
            self.assertTrue((Path(d)/'firewall.nft').exists())

    def test_invalid_install_argument_refused(self):
        r = subprocess.run([str(REPO/'darkportal'), 'install', 'tor', 'wlan0',
                            '192.168.77.1/24'], capture_output=True, text=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('install requires', r.stderr)


if __name__ == '__main__':
    unittest.main()
