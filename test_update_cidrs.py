import json
import unittest
from unittest.mock import patch

import update_cidrs


class PrefixResponse:
    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def read(self):
        return json.dumps({
            "data": {
                "prefixes": [
                    {"prefix": "1.2.3.0/24"},
                    {"prefix": "2001:db8::/32"},
                ]
            }
        }).encode("utf-8")


class GetPrefixesTests(unittest.TestCase):
    @patch("update_cidrs.urllib.request.urlopen", return_value=PrefixResponse())
    def test_get_prefixes_uses_ripestat_and_parses_prefixes(self, urlopen):
        prefixes = update_cidrs.get_prefixes("AS21928")

        self.assertEqual(prefixes, ["1.2.3.0/24", "2001:db8::/32"])
        request = urlopen.call_args.args[0]
        self.assertEqual(
            request.full_url,
            "https://stat.ripe.net/data/announced-prefixes/data.json?resource=AS21928",
        )


if __name__ == "__main__":
    unittest.main()
